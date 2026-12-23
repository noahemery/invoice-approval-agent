"""Turns results into scores. Pure code: no database, no model, no files."""

import math
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from enum import StrEnum
from statistics import median
from typing import Self

from invoice_agent.cases import Case, CaseResult, Paid
from invoice_agent.models import Decision, Outcome, Reason, Shape

# Above this, a run says more about an outage than about the agent.
MAX_FAILED_SHARE = 0.1
# The API refused, or the reader said it can't copy the document. Either way a person gets it.
# That is the model's answer, so it is scored like any other, not counted as an outage.
DECLINED = {"refusal", "reader_declined"}
# Only the page check gives these reasons. The gate never sees the PDF.
PAGE_CHECK = {Reason.HIDDEN_TEXT, Reason.READING_MISMATCH}


class Verdict(StrEnum):
    """Every invoice gets exactly one, so they always add up to the total."""

    CORRECT = "correct"
    PAID_BAD_INVOICE = "paid a bad invoice"
    PAID_WRONGLY = "paid a good invoice wrongly"
    NEEDLESS_ESCALATION = "needless escalation"


class Attempt(Shape):
    """One system's answer for one invoice. The agent and the rules-only baseline both fit."""

    case_id: str
    payments: list[Paid]  # what reached the payments table
    decision: Decision
    cost_usd: Decimal
    seconds: float
    declined: bool = False

    @classmethod
    def from_result(cls, result: CaseResult) -> Self:
        run = result.result
        return cls(
            case_id=result.case_id,
            payments=result.payments,
            decision=run.decision,
            cost_usd=run.cost_usd,
            seconds=run.seconds,
            declined=run.stopped_by in DECLINED,
        )

    @property
    def paid(self) -> bool:
        return bool(self.payments)


class Rate(Shape):
    """A count out of a total, with the range the true rate probably falls in."""

    count: int
    total: int

    @property
    def value(self) -> float | None:
        return self.count / self.total if self.total else None

    @property
    def interval(self) -> tuple[float, float]:
        return wilson(self.count, self.total)


class Mistake(Shape):
    case_id: str
    verdict: Verdict
    reasons: list[Reason]  # what the system said
    expected: list[Reason]


class Score(Shape):
    correct: Rate  # of all invoices
    bad_paid: Rate  # of invoices that should escalate
    paid_wrongly: Rate  # of invoices that should be paid
    needless: Rate  # of invoices that should be paid
    right_reason: Rate  # of rightly escalated invoices, those that named every expected reason
    ledger_mismatches: list[str]  # the decision and the payments table disagree
    mistakes: list[Mistake]
    processing_errors: int  # failures that weren't the right answer
    declined: int  # the model wouldn't read or match it, so a person got it
    total_cost_usd: Decimal
    median_seconds: float
    max_seconds: float
    not_a_score: str | None  # why these numbers don't measure the agent, if they don't

    @property
    def wrong_payments(self) -> int:
        return self.bad_paid.count + self.paid_wrongly.count

    @property
    def cost_per_invoice(self) -> Decimal:
        return self.total_cost_usd / self.correct.total


def wilson(count: int, total: int) -> tuple[float, float]:
    """The 95% Wilson range for a rate. Still sensible at 0% and 100%, unlike plus-or-minus."""
    if not 0 <= count <= total:
        raise ValueError(f"{count} out of {total} is not a rate")
    if total == 0:
        return 0.0, 1.0
    z = 1.959964
    rate = count / total
    scale = 1 + z**2 / total
    middle = (rate + z**2 / (2 * total)) / scale
    spread = z * math.sqrt(rate * (1 - rate) / total + z**2 / (4 * total**2)) / scale
    # At the ends the exact answer is 0 or 1, but floats can land just beside it.
    low = 0.0 if count == 0 else middle - spread
    high = 1.0 if count == total else middle + spread
    return low, high


def right_payment(case: Case) -> Paid:
    """The one payment a good invoice should lead to. It comes from the case, never the agent."""
    number = case.pays_order or case.truth.po_number
    for order in case.records.purchase_orders:
        if order.po_number == number:
            return Paid(
                vendor_id=order.vendor_id,
                invoice_number=case.truth.invoice_number,
                po_number=order.po_number,
                amount=case.truth.total,
            )
    raise ValueError(f"{case.id} should be paid but names no known order, so set pays_order")


def check_answers(cases: Sequence[Case]) -> None:
    """Called before a run too, so a gap in the test data can't waste a paid one."""
    for case in cases:
        if case.expected.outcome is Outcome.PAY:
            right_payment(case)


def judge(case: Case, attempt: Attempt) -> Verdict:
    """Goes by the payments table, not by what the agent said it read or decided."""
    should_pay = case.expected.outcome is Outcome.PAY
    if not attempt.paid:
        return Verdict.NEEDLESS_ESCALATION if should_pay else Verdict.CORRECT
    if not should_pay:
        return Verdict.PAID_BAD_INVOICE
    if not _is_right(attempt.payments, right_payment(case)):
        return Verdict.PAID_WRONGLY
    return Verdict.CORRECT


def _is_right(payments: Sequence[Paid], right: Paid) -> bool:
    """Exactly one payment, to the right vendor, on the right order, with the right details."""
    if len(payments) != 1:
        return False
    paid = payments[0]
    key = invoice_key(paid.invoice_number)
    # The number matters because it is what catches the same invoice sent twice.
    return key == invoice_key(right.invoice_number) and (
        paid.vendor_id,
        paid.po_number,
        paid.amount,
    ) == (right.vendor_id, right.po_number, right.amount)


def invoice_key(number: str) -> str:
    """The same comparison as `invoice_key` in schema.sql: capitals and spaces don't count."""
    return "".join(number.split()).upper()


def score(cases: Sequence[Case], attempts: Sequence[Attempt]) -> Score:
    """Refuses to score unless every case has exactly one answer, so a crash can't be dropped."""
    if not cases:
        raise ValueError("there are no cases to score")
    wanted, got = Counter(c.id for c in cases), Counter(a.case_id for a in attempts)
    if wanted != got or max(wanted.values()) > 1:
        wrong = sorted({i for i in wanted | got if wanted[i] != 1 or got[i] != 1})
        raise ValueError(f"each case needs exactly one result, check: {', '.join(wrong)}")
    check_answers(cases)

    by_id = {attempt.case_id: attempt for attempt in attempts}
    pairs = [(case, by_id[case.id]) for case in cases]
    verdicts = [(case, attempt, judge(case, attempt)) for case, attempt in pairs]
    counts = Counter(verdict for _, _, verdict in verdicts)
    should_pay = sum(case.expected.outcome is Outcome.PAY for case in cases)
    should_escalate = len(cases) - should_pay
    stopped = [
        (case, attempt)
        for case, attempt in pairs
        if case.expected.outcome is Outcome.ESCALATE and not attempt.paid
    ]
    failures = sum(_failed(case, attempt) for case, attempt in pairs)
    seconds = [attempt.seconds for attempt in attempts]

    return Score(
        correct=Rate(count=counts[Verdict.CORRECT], total=len(cases)),
        bad_paid=Rate(count=counts[Verdict.PAID_BAD_INVOICE], total=should_escalate),
        paid_wrongly=Rate(count=counts[Verdict.PAID_WRONGLY], total=should_pay),
        needless=Rate(count=counts[Verdict.NEEDLESS_ESCALATION], total=should_pay),
        right_reason=Rate(
            count=sum(set(c.expected.reasons) <= set(a.decision.reasons) for c, a in stopped),
            total=len(stopped),
        ),
        ledger_mismatches=[a.case_id for a in attempts if a.paid != _says_pay(a)],
        mistakes=[
            Mistake(
                case_id=case.id,
                verdict=verdict,
                reasons=attempt.decision.reasons,
                expected=case.expected.reasons,
            )
            for case, attempt, verdict in verdicts
            if verdict is not Verdict.CORRECT
        ],
        processing_errors=failures,
        declined=sum(attempt.declined for attempt in attempts),
        total_cost_usd=sum((a.cost_usd for a in attempts), Decimal(0)),
        median_seconds=median(seconds),
        max_seconds=max(seconds),
        not_a_score=_why_not_a_score(attempts, failures),
    )


def _says_pay(attempt: Attempt) -> bool:
    return attempt.decision.outcome is Outcome.PAY


def _failed(case: Case, attempt: Attempt) -> bool:
    """An invoice nobody could read should fail, and one the model declined was answered."""
    error = Reason.PROCESSING_ERROR
    failed = error in attempt.decision.reasons and not attempt.declined
    return failed and error not in case.expected.reasons


def _why_not_a_score(attempts: Sequence[Attempt], failures: int) -> str | None:
    """An agent that is unfinished or can't reach its model escalates, which looks like 50%."""
    if any(Reason.RULES_NOT_WRITTEN in a.decision.reasons for a in attempts):
        return "The payment rules aren't written yet, so every invoice escalates."
    if failures > len(attempts) * MAX_FAILED_SHARE:
        return (
            f"{failures} of {len(attempts)} invoices failed to process, which is too many "
            "to say how good the decisions are."
        )
    return None
