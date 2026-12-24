"""Run a whole training round with one command: make the invoices, train, then score.

uv run python run_round.py --out runs/third

If it stops, run the same command again. Finished steps are skipped, and training carries on from
the last quarter it finished. It never touches data/final or data/heldout.
"""

import argparse
import ctypes
import io
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from compare import KEEP_CLOSED
from readings import load_readings
from train import BASE_MODEL, RUN_FILE

from invoice_agent.cases import load_cases

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"


def run_round(args: argparse.Namespace) -> None:
    out: Path = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    log = out / "log.txt"
    keep_awake()
    if isinstance(sys.stdout, io.TextIOWrapper):
        # Piped output on Windows can't show the characters in progress bars.
        sys.stdout.reconfigure(errors="replace")

    if not (out / RUN_FILE).exists():
        # The generator writes the same invoices every time, so repeating this is safe.
        numbers = ["--count", str(args.count), "--seed", str(args.seed)]
        step(log, ["-m", "generator", "train", *numbers], HERE.parent)
        train = ["train.py", "--data", str(DATA / "train"), "--out", str(out)]
        train += ["--model", args.model, "--epochs", str(args.epochs)]
        if usable_checkpoints(out):
            train.append("--resume")
        step(log, train + cpu(args))

    models = [("untrained", ["--model", args.model])]
    if (args.before / RUN_FILE).exists():
        models.append((args.before.name, ["--adapter", str(args.before.resolve())]))
    else:
        say(log, f"No trained model in {args.before}, so it isn't in the comparison")
    models.append((out.name, ["--adapter", str(out)]))
    for dataset in ("dev", "dev2"):
        readings = [read(log, args, out, dataset, name, options) for name, options in models]
        compare(log, dataset, readings)
    # A model trained on the varied set has seen none of the practice vendors or designs either.
    compare(log, "practice", [read(log, args, out, "practice", *models[-1])])
    say(log, f"All done. Everything above is also in {log}")


def read(
    log: Path, args: argparse.Namespace, out: Path, dataset: str, name: str, options: list[str]
) -> Path:
    path = out / f"{dataset}-{name}.jsonl"
    if not finished(path, dataset):
        command = ["read_local.py", "--data", str(DATA / dataset), "--out", str(path), *options]
        step(log, [*command, "--batch-size", "4", *cpu(args)])
    return path


def finished(path: Path, dataset: str) -> bool:
    try:
        return len(load_readings(path)) == len(load_cases(DATA / dataset))
    except (FileNotFoundError, ValueError):  # not started, or cut off in the middle of a line
        return False


def usable_checkpoints(out: Path) -> bool:
    """Remove half-written checkpoints, which training would try to resume from and fail."""
    found = False
    for checkpoint in (out / "checkpoints").glob("checkpoint-*"):
        if (checkpoint / "trainer_state.json").exists():  # the last file to be written
            found = True
        else:
            shutil.rmtree(checkpoint)
    return found


def compare(log: Path, dataset: str, readings: list[Path]) -> None:
    say(log, f"Results on data/{dataset}")
    misses = [] if dataset in KEEP_CLOSED else ["--misses"]
    step(log, ["compare.py", "--data", str(DATA / dataset), *misses, *map(str, readings)])


def cpu(args: argparse.Namespace) -> list[str]:
    return ["--cpu"] if args.cpu else []


def step(log: Path, command: list[str], folder: Path = HERE) -> None:
    """Run one script, showing its output and saving it. A failure stops the round."""
    say(log, f"Running {' '.join(command)}")
    process = subprocess.Popen(
        [sys.executable, *command],
        cwd=folder,
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    assert process.stdout is not None
    with log.open("a", encoding="utf-8") as file:
        for line in process.stdout:
            print(line, end="", flush=True)
            file.write(line)
            file.flush()
    if process.wait() != 0:
        say(log, f"STOPPED: {command[0]} failed. The error is above.")
        raise SystemExit(1)


def say(log: Path, text: str) -> None:
    line = f"[{datetime.now():%H:%M}] {text}"
    print(line, flush=True)
    with log.open("a", encoding="utf-8") as file:
        file.write(line + "\n")


def keep_awake() -> None:
    """Stop Windows from going to sleep until this script ends. The screen can still turn off."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train and score one round.")
    parser.add_argument("--out", type=Path, required=True, help="a new folder for this round")
    parser.add_argument("--before", type=Path, default=Path("runs/second"), help="model to beat")
    parser.add_argument("--model", default=BASE_MODEL)
    parser.add_argument("--count", type=int, default=7500, help="training invoices to make")
    parser.add_argument("--epochs", type=float, default=1)
    parser.add_argument("--seed", type=int, default=3, help="which training invoices to make")
    parser.add_argument("--cpu", action="store_true", help="run without a GPU, for tests")
    return parser.parse_args(argv)


if __name__ == "__main__":
    run_round(parse_args())
