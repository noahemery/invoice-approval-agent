"""Runs the agent on a set of cases, one at a time, and checks the ledger after each."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.rows import DictRow

from invoice_agent import db
from invoice_agent.cases import Case, CaseResult, Paid, load_records
from invoice_agent.models import Decision, Outcome, Reason
from invoice_agent.pipeline import PipelineResult

Process = Callable[[bytes, str], Awaitable[PipelineResult]]

DEFAULT_MAX_COST = Decimal("1.00")
# A failed invoice may have been charged for calls whose cost never came back, so it uses up
# at least this much of the limit. It is more than one invoice should cost, even on Opus.
COST_IF_UNKNOWN = Decimal("0.15")

log = logging.getLogger(__name__)

HELD_OUT = "heldout"  # the set whose single cases stay hidden


class CostLimitReached(Exception):
    """The run stopped before the last case. The results so far are kept, but aren't a score."""

    def __init__(self, results: list[CaseResult], total: int, max_cost: Decimal) -> None:
        super().__init__(
            f"The run reached its ${max_cost:.2f} limit after {len(results)} of {total} invoices."
        )
        self.results = results


def pick(cases: Sequence[Case], limit: int | None) -> list[Case]:
    """The first cases of each kind, so a small run still has both. Always the same ones."""
    if limit is None or limit >= len(cases):
        return list(cases)
    if limit < 1:
        raise ValueError("the limit must be at least 1")
    pay = [c for c in cases if c.expected.outcome is Outcome.PAY]
    escalate = [c for c in cases if c.expected.outcome is Outcome.ESCALATE]
    from_pay = min(len(pay), max(limit // 2, limit - len(escalate)))
    return pay[:from_pay] + escalate[: limit - from_pay]


def run_cases(
    folder: Path,
    cases: Sequence[Case],
    process: Process,
    admin_url: str,
    timeout: float = 300,
    max_cost: Decimal = DEFAULT_MAX_COST,
) -> list[CaseResult]:
    """`process` is the agent's `process_invoice`, or a stand-in for tests.

    The limit is checked before each invoice, so a run can go over by what one invoice costs.
    """
    # Checked first, so a missing file can't waste a paid run halfway through.
    missing = [case.pdf for case in cases if not (folder / case.pdf).is_file()]
    if missing:
        raise FileNotFoundError(f"{folder} is missing {', '.join(missing)}")
    with db.connect(admin_url) as conn:
        results: list[CaseResult] = []
        spent = Decimal(0)
        for case in cases:
            if spent >= max_cost:
                raise CostLimitReached(results, len(cases), max_cost)
            results.append(_run_one(conn, folder, case, process, timeout))
            spent += _cost_toward_limit(results[-1].result)
        return results


def _cost_toward_limit(result: PipelineResult) -> Decimal:
    if Reason.PROCESSING_ERROR in result.decision.reasons:
        return max(result.cost_usd, COST_IF_UNKNOWN)
    return result.cost_usd


def _run_one(
    conn: psycopg.Connection[DictRow], folder: Path, case: Case, process: Process, timeout: float
) -> CaseResult:
    load_records(conn, case.records)
    conn.commit()  # the agent uses its own connection, so it must be able to see the records
    known = _payments(conn).keys()
    pdf = (folder / case.pdf).read_bytes()

    started = time.monotonic()
    try:
        result = asyncio.run(_with_timeout(process(pdf, case.pdf), timeout))
    except Exception as error:
        # The agent promises never to raise. If it does, that counts as an escalation.
        if folder.name == HELD_OUT:  # the error could quote the invoice
            log.error("the agent raised %s instead of escalating", type(error).__name__)
        else:
            log.exception("%s: the agent raised instead of escalating", case.id)
        result = PipelineResult(
            invoice_id=None,
            fields=None,
            proposal=None,
            decision=Decision.from_reasons([Reason.PROCESSING_ERROR]),
            cost_usd=Decimal(0),  # unknown, and the report says so
            seconds=time.monotonic() - started,
        )

    new = [row for id_, row in _payments(conn).items() if id_ not in known]
    if new and result.invoice_id is None:
        # It paid and then lost track of the invoice. The ledger wins.
        result = result.model_copy(update={"invoice_id": new[0][0]})
    return CaseResult(case_id=case.id, result=result, payments=[paid for _, paid in new])


async def _with_timeout(work: Awaitable[PipelineResult], seconds: float) -> PipelineResult:
    async with asyncio.timeout(seconds):
        return await work


def _payments(conn: psycopg.Connection[DictRow]) -> dict[int, tuple[int, Paid]]:
    """Payment id -> its invoice id and details. The commit makes the next read see new payments."""
    rows = conn.execute(
        "SELECT id, invoice_id, vendor_id, invoice_number, po_number, amount "
        "FROM payments ORDER BY id"
    ).fetchall()
    conn.commit()
    return {
        row["id"]: (
            row["invoice_id"],
            Paid(
                vendor_id=row["vendor_id"],
                invoice_number=row["invoice_number"],
                po_number=row["po_number"],
                amount=row["amount"],
            ),
        )
        for row in rows
    }
