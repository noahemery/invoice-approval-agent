"""One command runs the whole round, and running it again carries on where it stopped."""

import io
from pathlib import Path

import pytest
import run_round
from conftest import make_case, write_set
from readings import append_reading, make_reading

REAL_STEP = run_round.step


def test_progress_bars_do_not_crash_piped_output_on_windows(
    tmp_path: Path, commands: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    piped = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr("sys.stdout", piped)
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    REAL_STEP(tmp_path / "log.txt", ["-c", "print(chr(0x2588) * 3)"])
    assert "\u2588" * 3 in (tmp_path / "log.txt").read_text(encoding="utf-8")


@pytest.fixture
def commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Records each step instead of running it, and does just enough to look finished."""
    write_set(tmp_path / "data" / "dev", [make_case(1, "Birch & Co")])
    write_set(tmp_path / "data" / "dev2", [make_case(3, "Elm Tools")])
    write_set(tmp_path / "data" / "practice", [make_case(2, "Dune Paper")])
    monkeypatch.setattr(run_round, "DATA", tmp_path / "data")
    seen: list[list[str]] = []

    def pretend(log: Path, command: list[str], folder: Path = run_round.HERE) -> None:
        seen.append(command)
        if "--out" not in command:
            return
        out = Path(command[command.index("--out") + 1])
        if command[0] == "train.py":
            (out / run_round.RUN_FILE).write_text("{}")
        else:
            number = {"dev": 1, "practice": 2, "dev2": 3}[Path(command[2]).name]
            out.unlink(missing_ok=True)
            append_reading(
                out, make_reading(model="m", case_id=f"t-{number}", reply=None, seconds=1)
            )

    monkeypatch.setattr(run_round, "step", pretend)
    return seen


def options(tmp_path: Path) -> list[str]:
    return ["--out", str(tmp_path / "second"), "--before", str(tmp_path / "first")]


def test_a_round_trains_then_scores_without_the_final_sets(
    tmp_path: Path, commands: list[list[str]]
) -> None:
    (tmp_path / "first").mkdir()
    (tmp_path / "first" / run_round.RUN_FILE).write_text("{}")
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    names = [command[1] if command[0] == "-m" else command[0] for command in commands]
    reads = ["read_local.py"] * 3
    dev = [*reads, "compare.py"]
    assert names == ["generator", "train.py", *dev, *dev, "read_local.py", "compare.py"]
    folders = {Path(command[2]).name for command in commands if command[0] != "-m"}
    assert folders == {"train", "dev", "dev2", "practice"}


def test_running_it_again_skips_what_is_finished(tmp_path: Path, commands: list[list[str]]) -> None:
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    commands.clear()
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    assert [command[0] for command in commands] == ["compare.py"] * 3


def test_training_that_stopped_carries_on(tmp_path: Path, commands: list[list[str]]) -> None:
    checkpoints = tmp_path / "second" / "checkpoints"
    (checkpoints / "checkpoint-10").mkdir(parents=True)
    (checkpoints / "checkpoint-10" / "trainer_state.json").write_text("{}")
    (checkpoints / "checkpoint-20").mkdir()  # the power went out while it was being saved
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    assert "--resume" in commands[1]
    assert [folder.name for folder in checkpoints.iterdir()] == ["checkpoint-10"]


def test_training_starts_over_when_the_only_checkpoint_is_half_written(
    tmp_path: Path, commands: list[list[str]]
) -> None:
    (tmp_path / "second" / "checkpoints" / "checkpoint-10").mkdir(parents=True)
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    assert "--resume" not in commands[1]


def test_a_scoring_file_cut_off_midway_is_read_again(
    tmp_path: Path, commands: list[list[str]]
) -> None:
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    path = tmp_path / "second" / "dev-second.jsonl"
    path.write_text(path.read_text()[:30])
    commands.clear()
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    assert [command[0] for command in commands] == ["read_local.py", *["compare.py"] * 3]


def test_the_misses_are_logged_except_for_the_fair_check(
    tmp_path: Path, commands: list[list[str]]
) -> None:
    run_round.run_round(run_round.parse_args(options(tmp_path)))
    compares = [command for command in commands if command[0] == "compare.py"]
    listed = {Path(command[2]).name: "--misses" in command for command in compares}
    assert listed == {"dev": True, "dev2": False, "practice": True}


def test_a_failed_step_stops_the_round_and_is_logged(tmp_path: Path) -> None:
    log = tmp_path / "log.txt"
    with pytest.raises(SystemExit):
        run_round.step(log, ["-c", "print('out of memory'); raise SystemExit(3)"])
    assert "out of memory" in log.read_text(encoding="utf-8")
    assert "STOPPED" in log.read_text(encoding="utf-8")
