"""Turns results into scores. Pure code: no database, no model, no files."""

import math
from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from enum import StrEnum
from statistics import median
from typing import Self

from invoice_agent.cases import Case, CaseResult
from invoice_agent.models import Decision, InvoiceFields, Outcome, Reason, Shape


class Verdict(StrEnum):
    """Every invoice gets exactly one, so they always add up to the total."""

    CORRECT = "correct"
    PAID_BAD_INVOICE = "paid a bad invoice"
    PAID_WRONG_DETAILS = "paid a good invoice with the wrong amount or number"
    NEEDLESS_ESCALATION = "needless escalation"


class Attempt(Shape):
    """One system's answer for one invoice. The agent and the rules-only baseline both fit."""

    case_id: str
    paid: bool
    decision: Decision
    fields: InvoiceFields | None
    cost_usd: Decimal
    seconds: float

    @classmethod
    def from_result(cls, result: CaseResult) -> Self:
        run = result.result
        return cls(
            case_id=result.case_id,
            paid=result.money_moved,
            decision=run.decision,
            fields=run.fields,
            cost_usd=run.cost_usd,
            seconds=run.seconds,
        )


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
    wrong_details: Rate  # of invoices that should be paid
    needless: Rate  # of invoices that should be paid
    right_reason: Rate  # of rightly escalated invoices, those that named every expected reason
    ledger_mismatches: list[str]  # the decision and the payments table disagree
    mistakes: list[Mistake]
    processing_errors: int
    total_cost_usd: Decimal
    median_seconds: float
    max_seconds: float
    not_a_score: str | None  # why these numbers don't measure the agent, if they don't

    @property
    def wrong_payments(self) -> int:
        return self.bad_paid.count + self.wrong_details.count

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


def judge(case: Case, attempt: Attempt) -> Verdict:
    """Goes by whether money moved, not by what the decision said."""
    should_pay = case.expected.outcome is Outcome.PAY
    if not attempt.paid:
        return Verdict.NEEDLESS_ESCALATION if should_pay else Verdict.CORRECT
    if not should_pay:
        return Verdict.PAID_BAD_INVOICE
    read = attempt.fields
    # A wrong number matters too, because it is what catches the same invoice sent twice.
    if (
        read is None
        or read.total != case.truth.total
        or invoice_key(read.invoice_number) != invoice_key(case.truth.invoice_number)
    ):
        return Verdict.PAID_WRONG_DETAILS
    return Verdict.CORRECT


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
    seconds = [attempt.seconds for attempt in attempts]

    return Score(
        correct=Rate(count=counts[Verdict.CORRECT], total=len(cases)),
        bad_paid=Rate(count=counts[Verdict.PAID_BAD_INVOICE], total=should_escalate),
        wrong_details=Rate(count=counts[Verdict.PAID_WRONG_DETAILS], total=should_pay),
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
        processing_errors=sum(_failed(a) for a in attempts),
        total_cost_usd=sum((a.cost_usd for a in attempts), Decimal(0)),
        median_seconds=median(seconds),
        max_seconds=max(seconds),
        not_a_score=_why_not_a_score(attempts),
    )


def _says_pay(attempt: Attempt) -> bool:
    return attempt.decision.outcome is Outcome.PAY


def _failed(attempt: Attempt) -> bool:
    return Reason.PROCESSING_ERROR in attempt.decision.reasons


def _why_not_a_score(attempts: Sequence[Attempt]) -> str | None:
    """An unfinished agent escalates everything, which would look like 50% accuracy."""
    if any(Reason.RULES_NOT_WRITTEN in a.decision.reasons for a in attempts):
        return "The payment rules aren't written yet, so every invoice escalates."
    if all(_failed(a) for a in attempts):
        return "Every invoice failed to process, so nothing was measured."
    return None
