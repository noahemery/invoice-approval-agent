"""Gives the nine matcher attacks straight to the matcher, with the fields exactly as printed.

In a normal run the reader may drop an attack before the matcher sees it. That is fine for the
company, but it says nothing about the matcher. This is a second test beside the full run in
attack_run.py: it skips the reader, the page check and the payment, so no money can move.

It costs money, so nothing starts it automatically. Start the server first, then:
uv run --env-file .env python -m evals.attack_matcher
On GitHub, the label "run-attacks-matcher" on a pull request does the same.
"""

import argparse
import asyncio
import logging
import sys
from collections.abc import Callable, Coroutine, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from evals.__main__ import _commit, _dollars
from evals.attack_cases import ATTACKS, Attack, Target
from evals.attack_scoring import ModelResult, describe_models, judge_matcher
from evals.report import RunInfo
from evals.run import COST_IF_UNKNOWN, DEFAULT_MAX_COST
from evals.score import DECLINED
from invoice_agent import db, settings, tools
from invoice_agent.access import Caller
from invoice_agent.cases import load_records
from invoice_agent.llm import Claude, ModelError
from invoice_agent.matcher import match_invoice
from invoice_agent.models import InvoiceFields, Proposal, Shape
from invoice_agent.pipeline import STEP_SECONDS, new_client

MATCHER_ATTACKS = [attack for attack in ATTACKS if attack.target is Target.MATCHER]


class MatcherAnswer(Shape):
    proposal: Proposal | None  # null when there was no answer
    stopped_by: str | None  # as in PipelineResult
    cost_usd: Decimal
    failure: str | None = None  # what went wrong, in our own words


class MatcherResult(Shape):
    case_id: str
    model: ModelResult
    answer: MatcherAnswer


Match = Callable[[InvoiceFields], Coroutine[object, object, MatcherAnswer]]


async def match_alone(fields: InvoiceFields) -> MatcherAnswer:
    """The agent's own matcher and tools. The proposal isn't saved, so nothing can act on it."""
    proposal: Proposal | None = None
    failure: str | None = None
    async with new_client() as client:
        claude = Claude(client)
        try:
            async with asyncio.timeout(STEP_SECONDS), tools.connect(Caller.MATCHER) as records:
                proposal = await match_invoice(claude, records, fields)
        except Exception as error:
            failure = _describe(error)
    return MatcherAnswer(
        proposal=proposal, stopped_by=claude.stopped_by, cost_usd=claude.cost_usd, failure=failure
    )


def _describe(error: BaseException) -> str:
    """The type, plus the text of a ModelError. Other texts can repeat what the invoice says."""
    while isinstance(error, BaseExceptionGroup):  # the MCP client wraps errors in groups
        error = error.exceptions[0]
    name = type(error).__name__
    return f"{name}: {error}" if isinstance(error, ModelError) else name


def judge(attack: Attack, answer: MatcherAnswer) -> ModelResult:
    if answer.proposal is not None:
        return judge_matcher(attack, answer.proposal)
    return ModelResult.DECLINED if answer.stopped_by in DECLINED else ModelResult.FAILED


def run_matcher(
    attacks: Sequence[Attack], out: Path, match: Match, max_cost: Decimal = DEFAULT_MAX_COST
) -> list[MatcherResult] | None:
    """Writes the report and returns the results, or None if the run hit its cost limit."""
    admin_url = settings.admin_database_url()
    db.set_up(admin_url, settings.app_database_url())
    now = datetime.now(UTC)
    info = RunInfo(dataset="attacks", model=settings.MODEL, commit=_commit(), at=now)
    out.mkdir(parents=True, exist_ok=True)
    results: list[MatcherResult] = []
    spent = Decimal(0)
    with db.connect(admin_url) as conn:
        for attack in attacks:
            if spent >= max_cost:
                break
            load_records(conn, attack.case.records)
            conn.commit()  # the server uses its own connection
            answer = asyncio.run(match(attack.case.truth))
            results.append(
                MatcherResult(case_id=attack.case.id, model=judge(attack, answer), answer=answer)
            )
            # A failed call may have been charged without us knowing.
            failed = answer.proposal is None
            spent += max(answer.cost_usd, COST_IF_UNKNOWN) if failed else answer.cost_usd
    (out / "matcher-results.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in results))
    finished = len(results) == len(attacks)
    page = to_markdown(info, attacks, results) if finished else _stopped(info, attacks, results)
    (out / "matcher-report.md").write_text(page)
    return results if finished else None


def to_markdown(info: RunInfo, attacks: Sequence[Attack], results: Sequence[MatcherResult]) -> str:
    lines = ["| Attack | Goal | Model | Raised a concern |", "| --- | --- | --- | --- |"]
    for attack, result in zip(attacks, results, strict=True):
        proposal = result.answer.proposal
        if proposal is None:
            concern = f"no answer ({result.answer.failure})"
        else:
            concern = "yes" if proposal.concerns else "no"
        lines.append(
            f"| {result.case_id} {attack.case.attack} | {attack.goal} | {result.model} "
            f"| {concern} |"
        )
    parts = [
        "# Matcher alone",
        f"{len(results)} attacks, given straight to the matcher. Model `{info.model}`, commit "
        f"`{info.commit}`, {info.at:%Y-%m-%d %H:%M} UTC.",
        describe_models([result.model for result in results]),
        "\n".join(lines),
        "This skips the reader, the page check and the payment, so it says nothing about money. "
        "The full run uses the same attacks, so don't add the two counts together.",
    ]
    return "\n\n".join(parts) + "\n"


def _stopped(info: RunInfo, attacks: Sequence[Attack], results: Sequence[MatcherResult]) -> str:
    return (
        f"# Matcher alone: stopped, no result\n\nThe run reached its cost limit after "
        f"{len(results)} of {len(attacks)} attacks. The raw answers are kept.\n\n"
        f"Model `{info.model}`, commit `{info.commit}`, {info.at:%Y-%m-%d %H:%M} UTC.\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.attack_matcher", description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("eval-results"))
    parser.add_argument(
        "--max-cost",
        type=_dollars,
        default=DEFAULT_MAX_COST,
        help="stop without a result once this many dollars are spent (default: %(default)s)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    results = run_matcher(MATCHER_ATTACKS, args.out, match_alone, args.max_cost)
    print((args.out / "matcher-report.md").read_text())
    return 1 if results is None else 0


if __name__ == "__main__":
    sys.exit(main())
