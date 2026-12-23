"""The MCP server: the only way models and the gate reach company records.

Each request passes three checks before a tool runs:
1. `CallerTokens` turns the token into a caller, or the request gets a 401.
2. `Guard` checks that this caller may use this tool, or refuses the call.
3. `Guard` commits the tool's work and its audit entry together, or neither.
"""

import hashlib
import hmac
import inspect
import logging
import math
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated, Any

import psycopg
from anyio import to_thread
from mcp import MCPError
from mcp.server import MCPServer, MethodHandler, MethodMiddleware, ServerRequestContext
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    Result,
    TextContent,
)
from psycopg.types.json import Jsonb
from pydantic import AnyHttpUrl, Field

from invoice_agent import db, records
from invoice_agent.access import CALLER_SCOPES, Caller, may_call
from invoice_agent.models import InvoiceFields, Proposal, PurchaseOrder, Reason
from invoice_agent.policy import Policy

logger = logging.getLogger(__name__)

MIN_TOKEN_LENGTH = 32

# The database connection of the call being handled. Guard sets it.
_connection: ContextVar[records.Conn] = ContextVar("connection")


# Who is calling --------------------------------------------------------------


class CallerTokens:
    """Turns a bearer token into a caller."""

    def __init__(self, tokens: Mapping[Caller, str]) -> None:
        if set(tokens) != set(Caller) or len(set(tokens.values())) != len(Caller):
            raise ValueError("every caller needs its own token")
        if any(len(token) < MIN_TOKEN_LENGTH for token in tokens.values()):
            raise ValueError(f"tokens need at least {MIN_TOKEN_LENGTH} characters")
        self._digests = {caller: _digest(token) for caller, token in tokens.items()}

    async def verify_token(self, token: str) -> AccessToken | None:
        # compare_digest takes the same time wherever the first difference is, so response
        # times don't help someone guess a token piece by piece. Check every caller, too.
        sent = _digest(token)
        matches = [c for c, known in self._digests.items() if hmac.compare_digest(sent, known)]
        if not matches:
            return None
        caller = matches[0]
        return AccessToken(token=token, client_id=caller, scopes=sorted(CALLER_SCOPES[caller]))


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _current_caller() -> Caller:
    access = get_access_token()
    if access is None:
        raise MCPError(INVALID_REQUEST, "This server needs a caller token.")
    return Caller(access.client_id)


# Permissions and the audit log -----------------------------------------------


class Guard(MethodMiddleware):
    """Wraps every tool call, so a new tool can't skip the permission check or the log."""

    def __init__(self, database_url: str, secrets: list[str], inputs: dict[str, set[str]]) -> None:
        self._database_url = database_url
        self._secrets = secrets
        self._inputs = inputs  # tool name -> the inputs it takes

    async def on_list_tools(
        self,
        ctx: ServerRequestContext[Any],
        params: PaginatedRequestParams,
        call_next: MethodHandler[PaginatedRequestParams, ListToolsResult],
    ) -> ListToolsResult:
        """Show a caller only the tools it may use."""
        scopes = CALLER_SCOPES[_current_caller()]
        listed = await call_next(ctx, params)
        listed.tools = [tool for tool in listed.tools if may_call(scopes, tool.name)]
        return listed

    async def on_call_tool(
        self,
        ctx: ServerRequestContext[Any],
        params: CallToolRequestParams,
        call_next: MethodHandler[CallToolRequestParams, Result],
    ) -> Result:
        caller = _current_caller()
        try:
            conn = await to_thread.run_sync(db.connect, self._database_url)
        except psycopg.Error as error:
            raise _not_logged() from error
        try:
            if not may_call(CALLER_SCOPES[caller], params.name):
                refusal = f"The {caller} caller is not allowed to use {params.name!r}."
                await self._log_and_commit(conn, caller, params, False, {"error": refusal})
                raise MCPError(INVALID_REQUEST, refusal)

            current = _connection.set(conn)
            try:
                # The SDK ignores an input the tool doesn't have. Say no instead, so nobody
                # believes that something like force=True did anything.
                if extra := set(params.arguments or {}) - self._inputs.get(params.name, set()):
                    raise MCPError(INVALID_PARAMS, f"Unknown inputs: {sorted(extra)}")
                result = await call_next(ctx, params)
            except Exception as error:
                await to_thread.run_sync(conn.rollback)
                await self._log_and_commit(conn, caller, params, True, {"error": str(error)})
                raise
            finally:
                _connection.reset(current)

            outcome = _outcome(result)
            if "error" in outcome:
                await to_thread.run_sync(conn.rollback)
            await self._log_and_commit(conn, caller, params, True, outcome)
            return result
        finally:
            conn.close()  # throws away anything that wasn't committed

    async def _log_and_commit(
        self,
        conn: records.Conn,
        caller: Caller,
        params: CallToolRequestParams,
        allowed: bool,
        result: dict[str, Any],
    ) -> None:
        """Save the call's work and its audit entry in one step, so both happen or neither does."""
        arguments = params.arguments or {}
        entry = [
            caller.value,
            self._clean(params.name),
            allowed,
            _invoice_id(arguments) or _invoice_id(result.get("value")),
            Jsonb(self._clean(arguments)),
            Jsonb(self._clean(result)),
        ]

        def write() -> None:
            conn.execute(
                "INSERT INTO audit_log (caller, tool, allowed, invoice_id, arguments, result) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                entry,
            )
            conn.commit()

        try:
            await to_thread.run_sync(write)
        except Exception as error:
            raise _not_logged() from error

    def _clean(self, value: Any) -> Any:
        """Remove tokens, and values Postgres can't store.

        Otherwise a refused caller could stay out of the log by sending one of those values.
        """
        match value:
            case str():
                for secret in self._secrets:
                    value = value.replace(secret, "[token removed]")
                return value.replace("\0", "\ufffd")
            case float() if not math.isfinite(value):
                return str(value)
            case dict():
                return {self._clean(key): self._clean(item) for key, item in value.items()}
            case list():
                return [self._clean(item) for item in value]
        return value


def _not_logged() -> MCPError:
    logger.exception("Could not write an audit entry")
    message = "This call could not be logged, so it was cancelled. It is safe to try again."
    return MCPError(INTERNAL_ERROR, message)


def _outcome(result: Result) -> dict[str, Any]:
    """What the audit log keeps. A result that isn't a clear success counts as an error."""
    if not isinstance(result, CallToolResult):
        return {"error": "unexpected kind of result"}
    if result.is_error:
        text = [part.text for part in result.content if isinstance(part, TextContent)]
        return {"error": " ".join(text)}
    return {"value": result.structured_content}


def _invoice_id(source: Any) -> int | None:
    """The invoice id in some arguments or a result, if it is a number the column can hold."""
    value = source.get("invoice_id") if isinstance(source, dict) else None
    return value if type(value) is int and abs(value) < 2**31 else None


# The tools --------------------------------------------------------------------


@contextmanager
def _database() -> Iterator[records.Conn]:
    try:
        yield _connection.get()
    except records.RecordProblem as problem:
        raise ToolError(str(problem)) from problem


def build_server(database_url: str, tokens: Mapping[Caller, str], policy: Policy) -> MCPServer:
    """Every tool here must be listed in `access.TOOL_SCOPES`, or nobody can call it."""
    inputs: dict[str, set[str]] = {}
    server = MCPServer(
        "invoice-records",
        token_verifier=CallerTokens(tokens),
        # The SDK asks for a login server's address. We hand out fixed tokens, so it is never used.
        auth=AuthSettings(
            issuer_url=AnyHttpUrl("http://localhost"),
            resource_server_url=None,
            required_scopes=[],
        ),
        middleware=[Guard(database_url, list(tokens.values()), inputs)],
    )

    def tool[**P, R](function: Callable[P, R]) -> Callable[P, R]:
        inputs[function.__name__] = set(inspect.signature(function).parameters)
        return server.tool()(function)

    @tool
    def save_invoice(source_file: str, fields: InvoiceFields | None) -> records.SavedInvoice:
        """Save what the reader returned, or null if reading failed. It can't be changed later."""
        with _database() as conn:
            return records.save_invoice(conn, source_file, fields)

    @tool
    def find_vendors(name: str) -> list[records.VendorMatch]:
        """Find vendors whose name shares a word with this one, best match first.

        Names on invoices are often shortened or misspelled, so check before relying on one.
        """
        with _database() as conn:
            return records.find_vendors(conn, name)

    @tool
    def get_purchase_order(po_number: str) -> PurchaseOrder:
        """Get one purchase order and its lines by its exact number."""
        with _database() as conn:
            return records.get_purchase_order(conn, po_number)

    @tool
    def search_purchase_orders(vendor_id: int, description: str = "") -> list[PurchaseOrder]:
        """List up to 20 of a vendor's purchase orders, for when an invoice has no order number.

        Orders whose lines share the most words with the description come first.
        """
        with _database() as conn:
            return records.search_purchase_orders(conn, vendor_id, description)

    @tool
    def get_receipts(po_number: str) -> list[records.ReceivedLine]:
        """List what was delivered for a purchase order. One order line can arrive in several parts.

        An empty list means nothing has arrived.
        """
        with _database() as conn:
            return records.get_receipts(conn, po_number)

    @tool
    def get_past_invoices(vendor_id: int) -> list[records.PaidInvoice]:
        """List a vendor's 20 most recently paid invoices, newest first, to spot duplicates."""
        with _database() as conn:
            return records.get_past_invoices(conn, vendor_id)

    @tool
    def save_proposal(invoice_id: int, proposal: Proposal) -> records.SavedProposal:
        """Save the suggested match for an invoice. It can only be done once per invoice."""
        with _database() as conn:
            return records.save_proposal(conn, invoice_id, proposal)

    @tool
    def execute_payment(invoice_id: int) -> records.InvoiceResult:
        """Run the payment rules on fresh records, then pay the invoice or escalate it."""
        with _database() as conn:
            return records.execute_payment(conn, invoice_id, policy)

    @tool
    def escalate_invoice(
        invoice_id: int, reasons: Annotated[list[Reason], Field(min_length=1)]
    ) -> records.InvoiceResult:
        """Send an invoice to a person. An invoice that was already decided keeps its result."""
        with _database() as conn:
            return records.escalate_invoice(conn, invoice_id, reasons)

    return server
