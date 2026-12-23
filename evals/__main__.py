"""Start the server first: uv run --env-file .env invoice-agent serve

Then, in another terminal: uv run --env-file .env python -m evals data/practice --limit 10

To score a finished run again after a right answer was corrected, with no calls to the model:
uv run python -m evals data/heldout --answers <folder of saved results>
"""

import argparse
import json
import logging
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from evals.baseline import rules_only
from evals.reading import score_steps
from evals.report import RunInfo, stopped_early, to_json, to_markdown
from evals.run import DEFAULT_MAX_COST, CostLimitReached, Process, pick, run_cases
from evals.score import Attempt, Score, Verdict, check_answers, judge, score
from invoice_agent import db, settings
from invoice_agent.cases import Case, CaseResult, load_cases
from invoice_agent.pipeline import process_invoice
from invoice_agent.policy import load_policy

ROOT = Path(__file__).parents[1]


def evaluate(
    folder: Path,
    limit: int | None,
    out: Path,
    process: Process,
    max_cost: Decimal = DEFAULT_MAX_COST,
) -> Score | None:
    """Writes the report and returns the score, or None if the run hit its cost limit."""
    cases = pick(load_cases(folder), limit)
    if not cases:
        raise ValueError(f"{folder} has no cases")
    check_answers(cases)
    admin_url = settings.admin_database_url()
    db.set_up(admin_url, settings.app_database_url())
    now = datetime.now(UTC)
    info = RunInfo(dataset=folder.name, model=settings.MODEL, commit=_commit(), at=now)
    out.mkdir(parents=True, exist_ok=True)
    try:
        results = run_cases(folder, cases, process, admin_url, max_cost=max_cost)
    except CostLimitReached as stop:
        _save_results(out, stop.results)
        done = zip(cases, stop.results, strict=False)
        verdicts = [judge(case, Attempt.from_result(result)) for case, result in done]
        wrong = verdicts.count(Verdict.PAID_BAD_INVOICE) + verdicts.count(Verdict.PAID_WRONGLY)
        page, data = stopped_early(info, str(stop), wrong)
        (out / "report.md").write_text(page)
        (out / "report.json").write_text(data)
        return None
    return _write_report(info, cases, results, out)


def score_again(folder: Path, limit: int | None, out: Path, answers: Path) -> Score:
    """Scores the saved answers of a finished run against the right answers as they are now."""
    if out.resolve() == answers.resolve():
        raise ValueError("--out must be another folder, so the first report is kept")
    first = RunInfo.model_validate(json.loads((answers / "report.json").read_text())["run"])
    if first.dataset != folder.name:
        raise ValueError(f"these answers are for {first.dataset}, not {folder.name}")
    lines = (answers / "results.jsonl").read_text().splitlines()
    results = [CaseResult.model_validate_json(line) for line in lines]
    info = first.model_copy(
        update={"rescored": f"{datetime.now(UTC):%Y-%m-%d %H:%M} UTC at commit {_commit()}"}
    )
    out.mkdir(parents=True, exist_ok=True)
    return _write_report(info, pick(load_cases(folder), limit), results, out)


def _write_report(info: RunInfo, cases: list[Case], results: list[CaseResult], out: Path) -> Score:
    _save_results(out, results)
    policy = load_policy(ROOT / "config" / "policy.toml")
    by_id = {r.case_id: r for r in results}
    agent = score(cases, [Attempt.from_result(r) for r in results])
    plain = score(cases, [rules_only(c, by_id[c.id], policy) for c in cases])

    steps = score_steps(cases, results)
    (out / "report.json").write_text(to_json(info, agent, plain, steps))
    (out / "report.md").write_text(to_markdown(info, agent, plain, steps))
    return agent


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m evals", description=__doc__)
    parser.add_argument("folder", type=Path, help="a set of cases, such as data/practice")
    parser.add_argument("--limit", type=int, help="run only this many, half of each kind")
    parser.add_argument("--out", type=Path, default=Path("eval-results"))
    parser.add_argument(
        "--max-cost",
        type=_dollars,
        default=DEFAULT_MAX_COST,
        help="stop without a score once this many dollars are spent (default: %(default)s)",
    )
    parser.add_argument(
        "--answers", type=Path, help="score this finished run's saved answers again, for free"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    if args.answers:
        agent: Score | None = score_again(args.folder, args.limit, args.out, args.answers)
    else:
        agent = evaluate(args.folder, args.limit, args.out, process_invoice, args.max_cost)
    print((args.out / "report.md").read_text())
    # One wrong payment fails the run. Lower accuracy is for a person to judge.
    # So does stopping at the cost limit, because then there is no score.
    return 1 if agent is None or agent.wrong_payments else 0


def _save_results(out: Path, results: list[CaseResult]) -> None:
    """Every raw answer is kept, so any number in the report can be checked by hand."""
    (out / "results.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in results))


def _dollars(text: str) -> Decimal:
    try:
        amount = Decimal(text)
    except InvalidOperation:
        amount = Decimal(0)
    if not amount.is_finite() or amount <= 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not an amount above 0")
    return amount


def _commit() -> str:
    git = subprocess.run(
        ["git", "describe", "--always", "--dirty", "--exclude=*"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return git.stdout.strip() or "unknown"


if __name__ == "__main__":
    sys.exit(main())
