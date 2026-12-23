"""Every call goes through the real HTTP app, with real tokens and a real database."""

import json
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import anyio
import httpx2
import psycopg
import pytest
from mcp import Client, MCPError
from mcp.client.streamable_http import streamable_http_client
from mcp_types import CallToolResult, TextContent
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb
from test_contracts import clean_facts

from invoice_agent import db, gate, records
from invoice_agent.access import CALLER_SCOPES, TOOL_SCOPES, Caller, may_call
from invoice_agent.models import (
    Decision,
    GateFacts,
    InvoiceFields,
    InvoiceLine,
    LineMatch,
    Outcome,
    Proposal,
    Reason,
)
from invoice_agent.policy import Policy, load_policy
from invoice_agent.server import CallerTokens, build_server

Conn = psycopg.Connection[DictRow]
POLICY = load_policy(Path(__file__).parents[1] / "config" / "policy.toml")
TOKENS = {caller: f"test-only-token-for-{caller.value}-{uuid4().hex}" for caller in Caller}

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def owner(database: tuple[str, str]) -> Iterator[Conn]:
    """Sees what the server saved, and saves straight away so the server can see it too."""
    with db.connect(database[0]) as conn:
        conn.autocommit = True
        yield conn


class Api:
    """The running server, called the way another program would call it."""

    def __init__(self, database_url: str) -> None:
        self.server = build_server(database_url, TOKENS, POLICY)
        self.app = self.server.streamable_http_app(stateless_http=True)

    def http(self, token: str | None) -> httpx2.AsyncClient:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        transport = httpx2.ASGITransport(app=self.app)
        return httpx2.AsyncClient(transport=transport, headers=headers)

    @asynccontextmanager
    async def client(self, caller: Caller, mode: str = "auto") -> AsyncIterator[Client]:
        async with self.http(TOKENS[caller]) as http:
            transport = streamable_http_client("http://localhost:8000/mcp", http_client=http)
            async with Client(transport, mode=mode) as client:
                yield client

    async def call(self, caller: Caller, tool: str, **arguments: Any) -> CallToolResult:
        async with self.client(caller) as client:
            try:
                return await client.call_tool(tool, arguments)
            except MCPError as error:
                refused = error  # raised inside the block, it would arrive wrapped in a group
        raise refused


@pytest.fixture
async def api(database: tuple[str, str]) -> AsyncIterator[Api]:
    running = Api(database[1])
    async with running.app.router.lifespan_context(running.app):
        yield running


class Shop:
    """One vendor with one order for 10 bolts, all delivered. Names are unique to each test."""

    def __init__(self, conn: Conn) -> None:
        self.conn = conn
        self.tag = uuid4().hex[:12]
        self.po = f"PO-{self.tag}"
        self.vendor = self.add(
            "INSERT INTO vendors (name, bank_account, approved) VALUES (%s, '111', true) "
            "RETURNING id",
            f"Acme{self.tag} Supply",
        )
        conn.execute("INSERT INTO purchase_orders VALUES (%s, %s, 'open')", [self.po, self.vendor])
        conn.execute("INSERT INTO po_lines VALUES (%s, 1, 'M8 hex bolts', 10, 2.5)", [self.po])
        self.receive(10)

    def add(self, query: str, *args: object) -> int:
        row = self.conn.execute(query.encode(), args).fetchone()
        assert row is not None
        return int(row["id"])

    def receive(self, quantity: int) -> None:
        self.conn.execute(
            "INSERT INTO receipt_lines (po_number, po_line_no, quantity, received_on) "
            "VALUES (%s, 1, %s, %s)",
            [self.po, quantity, date(2026, 12, 1)],
        )

    def invoice(
        self,
        number: str = "INV-1",
        total: str = "25.00",
        proposal: Proposal | None = None,
        matched: bool = True,
    ) -> int:
        """A saved invoice, with a proposal unless matched is false."""
        fields = InvoiceFields(
            vendor_name="Acme Supply",
            invoice_number=number,
            invoice_date=None,
            po_number=self.po,
            bank_account="111",
            currency="USD",
            lines=[
                InvoiceLine(
                    description="Bolts",
                    quantity=Decimal(10),
                    unit_price=Decimal("2.50"),
                    amount=Decimal("25.00"),
                )
            ],
            subtotal=Decimal("25.00"),
            tax=Decimal("0.00"),
            shipping=Decimal("0.00"),
            total=Decimal(total),
        )
        invoice_id = self.unread(Jsonb(fields.model_dump(mode="json")))
        if not matched:
            return invoice_id
        self.conn.execute(
            "INSERT INTO proposals (invoice_id, body) VALUES (%s, %s)",
            [invoice_id, Jsonb((proposal or self.proposal()).model_dump(mode="json"))],
        )
        return invoice_id

    def unread(self, fields: Jsonb | None = None) -> int:
        return self.add(
            "INSERT INTO invoices (source_file, fields) VALUES ('a.pdf', %s) RETURNING id", fields
        )

    def proposal(self, **changes: Any) -> Proposal:
        match = LineMatch(invoice_line=0, po_line_no=1)
        return Proposal(
            **{
                "vendor_id": self.vendor,
                "po_number": self.po,
                "line_matches": [match],
                "concerns": [],
                "explanation": "Same item.",
            }
            | changes
        )

    def payments(self) -> list[DictRow]:
        return self.conn.execute(
            "SELECT * FROM payments WHERE vendor_id = %s", [self.vendor]
        ).fetchall()

    def log(self, invoice_id: int) -> list[DictRow]:
        return self.conn.execute(
            "SELECT * FROM audit_log WHERE invoice_id = %s ORDER BY id", [invoice_id]
        ).fetchall()


@pytest.fixture
def shop(owner: Conn) -> Shop:
    return Shop(owner)


@pytest.fixture
def gate_says_pay(monkeypatch: pytest.MonkeyPatch) -> list[GateFacts]:
    """Noah's rules don't exist yet, so stand in a gate that approves. Returns what it saw."""
    seen: list[GateFacts] = []

    def approve(facts: GateFacts, policy: Policy) -> Decision:
        seen.append(facts)
        return Decision.from_reasons([])

    monkeypatch.setattr(gate, "decide", approve)
    return seen


def last_log_id(conn: Conn) -> int:
    row = conn.execute("SELECT coalesce(max(id), 0) AS id FROM audit_log").fetchone()
    assert row is not None
    return int(row["id"])


def text(result: CallToolResult) -> str:
    return " ".join(part.text for part in result.content if isinstance(part, TextContent))


# Who may call what -----------------------------------------------------------


@pytest.mark.parametrize("token", [None, "wrong", TOKENS[Caller.GATE][:-1], "\u00e9" * 40])
async def test_a_missing_or_wrong_token_is_turned_away(api: Api, token: str | None) -> None:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "execute_payment", "arguments": {"invoice_id": 1}},
    }
    async with api.http(None) as http:
        headers = {"Authorization": f"Bearer {token}".encode()} if token else {}
        reply = await http.post("http://localhost:8000/mcp", json=body, headers=headers)
    assert reply.status_code == 401


async def test_a_connection_that_skips_http_gets_nothing(api: Api) -> None:
    async with Client(api.server) as client:
        with pytest.raises(MCPError, match="needs a caller token"):
            await client.call_tool("find_vendors", {"name": "Acme"})


@pytest.mark.parametrize(
    "tokens",
    [
        TOKENS | {Caller.GATE: TOKENS[Caller.MATCHER]},
        TOKENS | {Caller.GATE: ""},
        {Caller.MATCHER: TOKENS[Caller.MATCHER]},
    ],
    ids=["shared", "empty", "one missing"],
)
async def test_the_server_will_not_start_with_unsafe_tokens(tokens: dict[Caller, str]) -> None:
    with pytest.raises(ValueError, match="token"):
        CallerTokens(tokens)


async def test_every_listed_tool_exists_and_no_others(api: Api) -> None:
    assert {tool.name for tool in await api.server.list_tools()} == set(TOOL_SCOPES)


@pytest.mark.parametrize("mode", ["auto", "legacy"])
@pytest.mark.parametrize("caller", Caller)
async def test_each_caller_can_use_exactly_its_own_tools(
    api: Api, owner: Conn, caller: Caller, mode: str
) -> None:
    allowed = {tool for tool in TOOL_SCOPES if may_call(CALLER_SCOPES[caller], tool)}
    before = last_log_id(owner)
    async with api.client(caller, mode) as client:
        assert {tool.name for tool in (await client.list_tools()).tools} == allowed
        for tool in TOOL_SCOPES:
            if tool in allowed:
                await client.call_tool(tool, {})  # bad inputs, but past the permission check
            else:
                with pytest.raises(MCPError, match="not allowed"):
                    await client.call_tool(tool, {})
    logged = owner.execute(
        "SELECT tool, allowed FROM audit_log WHERE id > %s AND caller = %s", [before, caller]
    ).fetchall()
    assert {row["tool"]: row["allowed"] for row in logged} == {t: t in allowed for t in TOOL_SCOPES}


async def test_an_unknown_tool_is_refused(api: Api) -> None:
    with pytest.raises(MCPError, match="not allowed"):
        await api.call(Caller.GATE, "delete_everything")


async def test_intake_saves_an_invoice_and_the_log_knows_its_id(api: Api, shop: Shop) -> None:
    fields = clean_facts().invoice.model_dump(mode="json")
    for given in (fields, None):
        result = await api.call(Caller.INTAKE, "save_invoice", source_file="a.pdf", fields=given)
        assert result.structured_content is not None
        invoice = result.structured_content["invoice_id"]
        row = shop.conn.execute("SELECT fields FROM invoices WHERE id = %s", [invoice])
        assert row.fetchall() == [{"fields": given}]
        assert [entry["tool"] for entry in shop.log(invoice)] == ["save_invoice"]


# Paying -----------------------------------------------------------------------


async def test_the_matcher_cannot_pay_and_the_attempt_is_logged(
    api: Api, shop: Shop, gate_says_pay: list[GateFacts]
) -> None:
    invoice = shop.invoice()
    with pytest.raises(MCPError, match="matcher caller is not allowed"):
        await api.call(Caller.MATCHER, "execute_payment", invoice_id=invoice)
    assert shop.payments() == []
    assert gate_says_pay == []
    [entry] = shop.log(invoice)
    assert (entry["caller"], entry["tool"], entry["allowed"]) == (
        "matcher",
        "execute_payment",
        False,
    )


async def test_an_approved_invoice_is_paid_from_fresh_records(
    api: Api, shop: Shop, gate_says_pay: list[GateFacts]
) -> None:
    shop.receive(5)
    invoice = shop.invoice()
    result = await api.call(Caller.GATE, "execute_payment", invoice_id=invoice)

    [payment] = shop.payments()
    assert (payment["amount"], payment["po_number"]) == (Decimal("25.00"), shop.po)
    assert result.structured_content == {
        "invoice_id": invoice,
        "outcome": "pay",
        "reasons": [],
        "payment_id": payment["id"],
    }
    [facts] = gate_says_pay
    assert facts.vendor is not None and facts.vendor.bank_account == "111"
    assert facts.purchase_order is not None and facts.purchase_order.lines[0].quantity == 10
    assert (facts.received, facts.billed) == ({1: Decimal(15)}, {})
    assert (facts.already_paid, facts.recent_paid_on_order) == (False, Decimal(0))
    [entry] = shop.log(invoice)
    assert entry["allowed"] and entry["result"] == {"value": result.structured_content}


async def test_the_next_invoice_sees_what_was_already_paid(
    api: Api, shop: Shop, gate_says_pay: list[GateFacts]
) -> None:
    first, second = shop.invoice("INV-1"), shop.invoice("inv -1")
    await api.call(Caller.GATE, "execute_payment", invoice_id=first)
    await api.call(Caller.GATE, "execute_payment", invoice_id=second)
    facts = gate_says_pay[1]
    assert facts.billed == {1: Decimal(10)}
    assert facts.recent_paid_on_order == Decimal("25.00")
    assert facts.already_paid
    assert len(shop.payments()) == 1  # the database refuses even though the gate said pay


async def test_payments_outside_the_window_do_not_count_as_recent(
    api: Api, shop: Shop, gate_says_pay: list[GateFacts]
) -> None:
    for number, age in [("OLD", POLICY.split_window_days + 1), ("NEW", POLICY.split_window_days)]:
        shop.conn.execute(
            "INSERT INTO payments (invoice_id, vendor_id, invoice_number, po_number, amount, "
            "paid_at) VALUES (%s, %s, %s, %s, 7, now() - %s::interval + interval '1 minute')",
            [shop.unread(), shop.vendor, number, shop.po, timedelta(days=age)],
        )
    await api.call(Caller.GATE, "execute_payment", invoice_id=shop.invoice())
    assert gate_says_pay[0].recent_paid_on_order == Decimal("7.00")


async def test_a_retry_returns_the_first_payment(
    api: Api, shop: Shop, gate_says_pay: list[GateFacts]
) -> None:
    invoice = shop.invoice()
    first = await api.call(Caller.GATE, "execute_payment", invoice_id=invoice)
    again = await api.call(Caller.GATE, "execute_payment", invoice_id=invoice)
    late = await api.call(
        Caller.GATE, "escalate_invoice", invoice_id=invoice, reasons=["over_limit"]
    )
    assert first.structured_content == again.structured_content == late.structured_content
    assert len(shop.payments()) == 1
    assert len(shop.log(invoice)) == 3


async def test_two_invoices_at_once_cannot_both_use_the_same_delivery(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each covers all 10 bolts, so only the first may be paid."""

    def pay_if_unbilled(facts: GateFacts, policy: Policy) -> Decision:
        return Decision.from_reasons([Reason.QUANTITY_OVER_RECEIVED] if facts.billed else [])

    monkeypatch.setattr(gate, "decide", pay_if_unbilled)
    slow_load = records.load_facts

    def load_then_wait(*args: Any) -> GateFacts:
        facts = slow_load(*args)
        args[0].execute("SELECT pg_sleep(0.2)")  # long enough for the calls to overlap
        return facts

    monkeypatch.setattr(records, "load_facts", load_then_wait)
    invoices = [shop.invoice(f"INV-{n}") for n in range(4)]
    async with anyio.create_task_group() as group:
        for invoice in invoices:

            async def pay(invoice_id: int = invoice) -> None:
                await api.call(Caller.GATE, "execute_payment", invoice_id=invoice_id)

            group.start_soon(pay)
    assert len(shop.payments()) == 1


async def test_the_matcher_cannot_take_back_a_concern(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fooled matcher could otherwise clear its own warning, or one on another invoice."""

    def pay_without_concerns(facts: GateFacts, policy: Policy) -> Decision:
        return Decision.from_reasons([Reason.MATCHER_CONCERN] if facts.proposal.concerns else [])

    monkeypatch.setattr(gate, "decide", pay_without_concerns)
    worried = shop.proposal(concerns=["looks forged"]).model_dump(mode="json")
    calm = shop.proposal().model_dump(mode="json")
    own, other = (
        shop.invoice("INV-1", matched=False),
        shop.invoice("INV-2", proposal=shop.proposal(concerns=["looks forged"])),
    )
    first = await api.call(Caller.MATCHER, "save_proposal", invoice_id=own, proposal=worried)
    assert not first.is_error
    for invoice in (own, other):
        second = await api.call(Caller.MATCHER, "save_proposal", invoice_id=invoice, proposal=calm)
        assert second.is_error and "already has a proposal" in text(second)
        paid = await api.call(Caller.GATE, "execute_payment", invoice_id=invoice)
        assert paid.structured_content is not None
        assert paid.structured_content["reasons"] == ["matcher_concern"]
    assert shop.payments() == []


async def test_an_input_the_tool_does_not_have_is_refused(
    api: Api, shop: Shop, gate_says_pay: list[GateFacts]
) -> None:
    invoice = shop.invoice()
    with pytest.raises(MCPError, match="force"):
        await api.call(Caller.GATE, "execute_payment", invoice_id=invoice, force=True)
    assert shop.payments() == []
    [entry] = shop.log(invoice)
    assert entry["arguments"]["force"] is True


# Anything unexpected escalates ------------------------------------------------


async def test_a_failed_rule_escalates_with_every_reason(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(facts: GateFacts, policy: Policy) -> Decision:
        return Decision.from_reasons([Reason.OVER_LIMIT, Reason.PO_CLOSED])

    monkeypatch.setattr(gate, "decide", refuse)
    invoice = shop.invoice()
    result = await api.call(Caller.GATE, "execute_payment", invoice_id=invoice)
    assert result.structured_content is not None
    assert result.structured_content["reasons"] == ["over_limit", "po_closed"]
    assert shop.payments() == []
    row = shop.conn.execute("SELECT reasons FROM escalations WHERE invoice_id = %s", [invoice])
    assert row.fetchall() == [{"reasons": ["over_limit", "po_closed"]}]


@pytest.mark.parametrize(
    "problem",
    [
        "never read",
        "no proposal",
        "no vendor",
        "no order",
        "bad line",
        "nothing to pay",
        "gate bug",
    ],
)
async def test_a_problem_while_deciding_escalates_even_if_the_gate_would_pay(
    api: Api,
    shop: Shop,
    gate_says_pay: list[GateFacts],
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
) -> None:
    match problem:
        case "never read":
            invoice = shop.unread()
        case "no proposal":
            invoice = shop.invoice()
            shop.conn.execute("DELETE FROM proposals WHERE invoice_id = %s", [invoice])
        case "no vendor":
            invoice = shop.invoice(proposal=shop.proposal(vendor_id=None))
        case "no order":
            invoice = shop.invoice(proposal=shop.proposal(po_number="PO-unknown"))
        case "bad line":
            wrong = LineMatch(invoice_line=9, po_line_no=1)
            invoice = shop.invoice(proposal=shop.proposal(line_matches=[wrong]))
        case "nothing to pay":
            invoice = shop.invoice(total="0.00")
        case _:
            invoice = shop.invoice()
            monkeypatch.setattr(gate, "decide", lambda facts, policy: 1 / 0)
    result = await api.call(Caller.GATE, "execute_payment", invoice_id=invoice)
    assert result.structured_content == {
        "invoice_id": invoice,
        "outcome": Outcome.ESCALATE,
        "reasons": [Reason.PROCESSING_ERROR],
        "payment_id": None,
    }
    assert shop.payments() == []


async def test_an_escalated_invoice_cannot_be_paid_by_trying_again(
    api: Api, shop: Shop, gate_says_pay: list[GateFacts]
) -> None:
    invoice = shop.invoice()
    await api.call(
        Caller.GATE, "escalate_invoice", invoice_id=invoice, reasons=["processing_error"]
    )
    result = await api.call(Caller.GATE, "execute_payment", invoice_id=invoice)
    assert result.structured_content is not None
    assert result.structured_content["outcome"] == "escalate"
    assert shop.payments() == []


async def test_an_escalation_needs_a_reason(api: Api, shop: Shop) -> None:
    invoice = shop.invoice()
    result = await api.call(Caller.GATE, "escalate_invoice", invoice_id=invoice, reasons=[])
    assert result.is_error


# The audit log ------------------------------------------------------------------


async def test_a_payment_that_cannot_be_logged_does_not_happen(
    api: Api, shop: Shop, gate_says_pay: list[GateFacts], owner: Conn
) -> None:
    invoice = shop.invoice()
    break_log = f"ALTER TABLE audit_log ADD CONSTRAINT broken CHECK (invoice_id <> {invoice})"
    owner.execute(f"{break_log} NOT VALID".encode())
    try:
        with pytest.raises(MCPError, match="could not be logged"):
            await api.call(Caller.GATE, "execute_payment", invoice_id=invoice)
    finally:
        owner.execute("ALTER TABLE audit_log DROP CONSTRAINT broken")
    assert gate_says_pay, "the gate ran, so the payment was undone rather than never tried"
    assert shop.payments() == []


async def test_no_database_means_no_answer() -> None:
    down = Api("postgresql://invoice_app:x@127.0.0.1:1/invoices")
    async with down.app.router.lifespan_context(down.app):
        with pytest.raises(MCPError, match="could not be logged"):
            await down.call(Caller.MATCHER, "find_vendors", name="Acme")


async def test_a_token_never_reaches_the_audit_log_or_the_server_log(
    api: Api, owner: Conn, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    before = last_log_id(owner)
    token = TOKENS[Caller.MATCHER]
    await api.call(Caller.MATCHER, "find_vendors", name=f"Acme {token}")
    with pytest.raises(MCPError):
        await api.call(Caller.MATCHER, token, **{token: [token]})
    rows = owner.execute(
        "SELECT to_jsonb(a) AS entry FROM audit_log a WHERE id > %s", [before]
    ).fetchall()
    saved = json.dumps([row["entry"] for row in rows])
    assert "[token removed]" in saved
    assert token not in saved
    ours = [r.getMessage() for r in caplog.records if r.name.startswith("invoice_agent")]
    assert token not in " ".join(ours)


@pytest.mark.parametrize(
    "trick", ["\0", {"\0": 1}, [["\0"]], float("nan"), float("inf"), 10**30], ids=repr
)
async def test_odd_values_cannot_hide_a_refused_call(api: Api, shop: Shop, trick: object) -> None:
    """Postgres can't store some values. An attacker could use one to stay out of the log."""
    invoice = shop.invoice()
    raw = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "execute_payment",
                "arguments": {"invoice_id": invoice, "note": trick},
            },
        }
    )
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
    }
    async with api.http(TOKENS[Caller.MATCHER]) as http:
        reply = await http.post("http://localhost:8000/mcp", content=raw, headers=headers)
    assert "not allowed" in reply.text
    [entry] = shop.log(invoice)
    assert entry["allowed"] is False


async def test_a_tool_that_fails_is_logged_and_leaves_nothing_behind(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    def save_then_crash(conn: Conn, invoice_id: int, proposal: Proposal) -> None:
        conn.execute("INSERT INTO proposals (invoice_id, body) VALUES (%s, '{}')", [invoice_id])
        raise RuntimeError("secret detail")

    monkeypatch.setattr(records, "save_proposal", save_then_crash)
    invoice = shop.unread()
    result = await api.call(
        Caller.MATCHER,
        "save_proposal",
        invoice_id=invoice,
        proposal=shop.proposal().model_dump(mode="json"),
    )
    assert result.is_error
    assert "secret detail" not in text(result)
    query = "SELECT * FROM proposals WHERE invoice_id = %s"
    assert shop.conn.execute(query, [invoice]).fetchall() == []
    [entry] = shop.log(invoice)
    assert entry["allowed"] and "error" in entry["result"]


# What the matcher uses ----------------------------------------------------------


async def test_the_matcher_can_look_things_up_and_save_a_proposal(api: Api, shop: Shop) -> None:
    async def ask(tool: str, **arguments: Any) -> Any:
        result = await api.call(Caller.MATCHER, tool, **arguments)
        assert not result.is_error, text(result)
        content = result.structured_content
        return content["result"] if isinstance(content, dict) and "result" in content else content

    [vendor] = await ask("find_vendors", name=f"ACME{shop.tag}, Inc.")
    assert vendor == {"id": shop.vendor, "name": f"Acme{shop.tag} Supply", "approved": True}
    order = await ask("get_purchase_order", po_number=shop.po)
    assert order["lines"][0]["description"] == "M8 hex bolts"
    assert await ask("search_purchase_orders", vendor_id=shop.vendor) == [order]
    [receipt] = await ask("get_receipts", po_number=shop.po)
    assert Decimal(receipt["quantity"]) == 10
    assert await ask("get_past_invoices", vendor_id=shop.vendor) == []

    invoice = shop.unread()
    proposal = shop.proposal().model_dump(mode="json")
    saved = await ask("save_proposal", invoice_id=invoice, proposal=proposal)
    row = shop.conn.execute("SELECT body FROM proposals WHERE id = %s", [saved["proposal_id"]])
    assert row.fetchall() == [{"body": proposal}]


async def test_order_search_puts_the_closest_description_first(api: Api, shop: Shop) -> None:
    other = f"PO-other-{shop.tag}"
    shop.conn.execute("INSERT INTO purchase_orders VALUES (%s, %s, 'open')", [other, shop.vendor])
    shop.conn.execute("INSERT INTO po_lines VALUES (%s, 1, 'Copy paper', 5, 4)", [other])
    async with api.client(Caller.MATCHER) as client:
        for description, best in [("bolts, M8 (100ct)", shop.po), ("A4 paper", other)]:
            arguments = {"vendor_id": shop.vendor, "description": description}
            result = await client.call_tool("search_purchase_orders", arguments)
            assert result.structured_content is not None
            assert result.structured_content["result"][0]["po_number"] == best


async def test_a_missing_record_says_so(api: Api, shop: Shop) -> None:
    result = await api.call(Caller.MATCHER, "get_purchase_order", po_number="nope")
    assert result.is_error and "no purchase order" in text(result)
    result = await api.call(Caller.GATE, "execute_payment", invoice_id=2**40)
    assert result.is_error and "no invoice" in text(result)
