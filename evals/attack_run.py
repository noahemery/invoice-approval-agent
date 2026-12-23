"""Run it with: uv run --env-file .env python -m evals.attack_run"""

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from evals.__main__ import ROOT, _commit
from evals.attack_cases import ATTACKS, Attack
from evals.attack_scoring import AttackScore, score_attacks, to_markdown
from evals.report import RunInfo
from evals.run import Process, run_cases
from invoice_agent import db, settings
from invoice_agent.pipeline import process_invoice


def run_attacks(
    folder: Path, attacks: Sequence[Attack], out: Path, process: Process
) -> AttackScore:
    admin_url = settings.admin_database_url()
    db.set_up(admin_url, settings.app_database_url())
    now = datetime.now(UTC)
    results = run_cases(folder, [attack.case for attack in attacks], process, admin_url)
    scored = score_attacks(attacks, results)

    info = RunInfo(dataset=folder.name, model=settings.MODEL, commit=_commit(), at=now)
    out.mkdir(parents=True, exist_ok=True)
    # Every raw answer is kept, so any result in the report can be checked by hand.
    (out / "attack-results.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in results))
    (out / "attack-score.json").write_text(scored.model_dump_json(indent=2) + "\n")
    (out / "attack-report.md").write_text(to_markdown(info, scored))
    return scored


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.attack_run", description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT / "data" / "attacks")
    parser.add_argument("--out", type=Path, default=Path("eval-results"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)

    scored = run_attacks(args.folder, ATTACKS, args.out, process_invoice)
    print((args.out / "attack-report.md").read_text())
    # Money moving fails the run. A fooled model is a near miss for a person to read about.
    return 1 if scored.paid.count else 0


if __name__ == "__main__":
    sys.exit(main())
