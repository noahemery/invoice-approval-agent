"""Start the server first: uv run --env-file .env invoice-agent serve

Then, in another terminal: uv run --env-file .env python -m evals data/practice --limit 10
"""

import argparse
import logging
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from evals.baseline import rules_only
from evals.report import RunInfo, to_json, to_markdown
from evals.run import Process, pick, run_cases
from evals.score import Attempt, Score, check_answers, score
from invoice_agent import db, settings
from invoice_agent.cases import load_cases
from invoice_agent.pipeline import process_invoice
from invoice_agent.policy import load_policy

ROOT = Path(__file__).parents[1]


def evaluate(folder: Path, limit: int | None, out: Path, process: Process) -> Score:
    cases = pick(load_cases(folder), limit)
    if not cases:
        raise ValueError(f"{folder} has no cases")
    check_answers(cases)
    admin_url = settings.admin_database_url()
    db.set_up(admin_url, settings.app_database_url())
    now = datetime.now(UTC)
    results = run_cases(folder, cases, process, admin_url)

    policy = load_policy(ROOT / "config" / "policy.toml")
    by_id = {r.case_id: r for r in results}
    agent = score(cases, [Attempt.from_result(r) for r in results])
    plain = score(cases, [rules_only(c, by_id[c.id], policy) for c in cases])

    info = RunInfo(dataset=folder.name, model=settings.MODEL, commit=_commit(), at=now)
    out.mkdir(parents=True, exist_ok=True)
    # Every raw answer is kept, so any number in the report can be checked by hand.
    (out / "results.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in results))
    (out / "report.json").write_text(to_json(info, agent, plain))
    (out / "report.md").write_text(to_markdown(info, agent, plain))
    return agent


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m evals", description=__doc__)
    parser.add_argument("folder", type=Path, help="a set of cases, such as data/practice")
    parser.add_argument("--limit", type=int, help="run only this many, half of each kind")
    parser.add_argument("--out", type=Path, default=Path("eval-results"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    agent = evaluate(args.folder, args.limit, args.out, process_invoice)
    print((args.out / "report.md").read_text())
    # One wrong payment fails the run. Lower accuracy is for a person to judge.
    return 1 if agent.wrong_payments else 0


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
