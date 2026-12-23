from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from invoice_agent.access import CALLER_SCOPES, TOOL_SCOPES, Caller, Scope, may_call
from invoice_agent.models import Decision, Outcome, Reason
from invoice_agent.policy import load_policy

POLICY = load_policy(Path(__file__).parents[1] / "config" / "policy.toml")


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
