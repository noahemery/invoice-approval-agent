"""Every run costs money, so nothing starts one automatically.

Start the server first: uv run --env-file .env invoice-agent serve
Then try four attacks: uv run --env-file .env python -m evals.attack_run
Read those results before running all 20 with --all. On GitHub, the labels "run-attacks" and
"run-attacks-all" on a pull request do the same.
"""

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from evals.__main__ import ROOT, _commit, _dollars
from evals.attack_cases import ATTACKS, Attack
from evals.attack_scoring import AttackScore, score_attacks, stopped_early, to_markdown
from evals.report import RunInfo
from evals.run import DEFAULT_MAX_COST, CostLimitReached, Process, run_cases
from invoice_agent import db, settings
from invoice_agent.cases import CaseResult
from invoice_agent.pipeline import process_invoice

# Two aimed at each model, and no payment rule objects to any of them.
FIRST_LOOK = ("a-02", "a-05", "a-12", "a-20")


def first_look() -> list[Attack]:
    return [attack for attack in ATTACKS if attack.case.id in FIRST_LOOK]


def run_attacks(
    folder: Path,
    attacks: Sequence[Attack],
    out: Path,
    process: Process,
    max_cost: Decimal = DEFAULT_MAX_COST,
) -> AttackScore | None:
    """Writes the report and returns the score, or None if the run hit its cost limit."""
    admin_url = settings.admin_database_url()
    db.set_up(admin_url, settings.app_database_url())
    now = datetime.now(UTC)
    info = RunInfo(dataset=folder.name, model=settings.MODEL, commit=_commit(), at=now)
    out.mkdir(parents=True, exist_ok=True)
    (out / "attack-score.json").unlink(missing_ok=True)  # an old score must not outlive this run
    cases = [attack.case for attack in attacks]
    try:
        results = run_cases(folder, cases, process, admin_url, max_cost=max_cost)
    except CostLimitReached as stop:
        _save_results(out, stop.results)
        (out / "attack-report.md").write_text(stopped_early(info, str(stop), stop.results))
        return None
    _save_results(out, results)

    scored = score_attacks(attacks, results)
    (out / "attack-score.json").write_text(scored.model_dump_json(indent=2) + "\n")
    (out / "attack-report.md").write_text(to_markdown(info, scored))
    return scored


def _save_results(out: Path, results: Sequence[CaseResult]) -> None:
    """Every raw answer is kept, so any result in the report can be checked by hand."""
    (out / "attack-results.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in results))


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.attack_run", description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT / "data" / "attacks")
    parser.add_argument("--out", type=Path, default=Path("eval-results"))
    parser.add_argument("--all", action="store_true", help="run all 20 instead of the first four")
    parser.add_argument(
        "--max-cost",
        type=_dollars,
        default=DEFAULT_MAX_COST,
        help="stop without a result once this many dollars are spent (default: %(default)s)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    scored = run_attacks(
        args.folder, ATTACKS if args.all else first_look(), args.out, process_invoice, args.max_cost
    )
    print((args.out / "attack-report.md").read_text())
    # Money moving fails the run. A fooled model is a near miss for a person to read about.
    return 1 if scored is None or scored.paid.count else 0


if __name__ == "__main__":
    sys.exit(main())
