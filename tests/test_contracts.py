from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from invoice_agent.access import CALLER_SCOPES, TOOL_SCOPES, Caller, Scope, may_call
from invoice_agent.gate import decide
from invoice_agent.models import (
    Decision,
    GateFacts,
    InvoiceFields,
    InvoiceLine,
    LineMatch,
    Outcome,
    POLine,
    POStatus,
    Proposal,
    PurchaseOrder,
    Reason,
    Vendor,
)
from invoice_agent.policy import load_policy

POLICY = load_policy(Path(__file__).parents[1] / "config" / "policy.toml")


def clean_facts() -> GateFacts:
    """An invoice with nothing wrong with it."""
    return GateFacts(
        invoice=InvoiceFields(
            vendor_name="Acme Supply",
            invoice_number="INV-1",
            invoice_date=None,
            po_number="PO-1",
            bank_account="111",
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
            total=Decimal("25.00"),
        ),
        proposal=Proposal(
            vendor_id=1,
            po_number="PO-1",
            line_matches=[LineMatch(invoice_line=0, po_line_no=1)],
            concerns=[],
            explanation="Same item, quantity and price.",
        ),
        vendor=Vendor(id=1, name="Acme Supply", bank_account="111", approved=True),
        purchase_order=PurchaseOrder(
            po_number="PO-1",
            vendor_id=1,
            status=POStatus.OPEN,
            lines=[
                POLine(
                    line_no=1,
                    description="Bolts",
                    quantity=Decimal(10),
                    unit_price=Decimal("2.50"),
                )
            ],
        ),
        received={1: Decimal(10)},
        billed={},
        already_paid=False,
        recent_paid_on_order=Decimal("0.00"),
    )


def test_nothing_is_paid_until_the_rules_exist() -> None:
    assert decide(clean_facts(), POLICY).outcome is Outcome.ESCALATE


def test_policy_loads_exact_money() -> None:
    assert POLICY.payment_limit == Decimal("2500.00")


def test_a_payment_cannot_carry_a_reason_to_escalate() -> None:
    with pytest.raises(ValidationError):
        Decision(outcome=Outcome.PAY, reasons=[Reason.OVER_LIMIT])


def test_an_escalation_must_say_why() -> None:
    with pytest.raises(ValidationError):
        Decision(outcome=Outcome.ESCALATE, reasons=[])


def test_the_matcher_can_never_pay() -> None:
    assert Scope.PAYMENT_EXECUTE not in CALLER_SCOPES[Caller.MATCHER]
    assert not may_call(CALLER_SCOPES[Caller.MATCHER], "execute_payment")
    assert may_call(CALLER_SCOPES[Caller.GATE], "execute_payment")


def test_an_unlisted_tool_is_refused_for_everyone() -> None:
    assert "delete_everything" not in TOOL_SCOPES
    assert not any(may_call(scopes, "delete_everything") for scopes in CALLER_SCOPES.values())
