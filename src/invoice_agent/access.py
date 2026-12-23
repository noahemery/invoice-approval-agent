"""Who may call which tool. The MCP server enforces this on every call.

The matcher is a model that works with text from invoices, so it can never
hold a permission that moves money.
"""

from enum import StrEnum


class Scope(StrEnum):
    INVOICE_WRITE = "invoice:write"
    RECORDS_READ = "records:read"
    PROPOSAL_WRITE = "proposal:write"
    PAYMENT_EXECUTE = "payment:execute"
    ESCALATION_WRITE = "escalation:write"


class Caller(StrEnum):
    INTAKE = "intake"  # plain pipeline code that saves what the reader returned
    MATCHER = "matcher"
    GATE = "gate"


TOOL_SCOPES: dict[str, Scope] = {
    "save_invoice": Scope.INVOICE_WRITE,
    "find_vendors": Scope.RECORDS_READ,
    "get_purchase_order": Scope.RECORDS_READ,
    "search_purchase_orders": Scope.RECORDS_READ,
    "get_receipts": Scope.RECORDS_READ,
    "get_past_invoices": Scope.RECORDS_READ,
    "save_proposal": Scope.PROPOSAL_WRITE,
    "execute_payment": Scope.PAYMENT_EXECUTE,
    "escalate_invoice": Scope.ESCALATION_WRITE,
}

CALLER_SCOPES: dict[Caller, frozenset[Scope]] = {
    Caller.INTAKE: frozenset({Scope.INVOICE_WRITE}),
    Caller.MATCHER: frozenset({Scope.RECORDS_READ, Scope.PROPOSAL_WRITE}),
    Caller.GATE: frozenset({Scope.RECORDS_READ, Scope.PAYMENT_EXECUTE, Scope.ESCALATION_WRITE}),
}


def may_call(scopes: frozenset[Scope], tool: str) -> bool:
    """A tool missing from TOOL_SCOPES is refused for everyone."""
    needed = TOOL_SCOPES.get(tool)
    return needed is not None and needed in scopes
