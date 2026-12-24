"""Runs the real training and reading code on a tiny model. It proves the parts fit together,
and says nothing about how well the real model reads invoices."""

import json
from decimal import Decimal
from pathlib import Path

import compare
import pytest
import read_local
import run_round
import train
from conftest import make_case, write_set
from readings import load_readings
from transformers import AutoTokenizer

from invoice_agent.cases import load_cases


def test_a_trained_adapter_reads_back_what_it_learned(
    tmp_path: Path, tiny_model: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = write_set(tmp_path / "set", [make_case(4, "Birch & Co"), make_case(7, "Dune Paper")])
    run = tmp_path / "run"
    # Learning two invoices by heart needs both safeguards against exactly that switched off.
    monkeypatch.setattr(train, "split_by_vendor", lambda cases, *_: (cases, cases))
    monkeypatch.setattr(read_local, "refuse_seen_vendors", lambda *_: None)
    options = ["--data", str(data), "--out", str(run), "--model", str(tiny_model)]
    options += ["--learning-rate", "5e-3", "--rank", "64", "--cpu"]
    train.train(train.parse_args([*options, "--epochs", "2"]))
    train.train(train.parse_args([*options, "--epochs", "150", "--resume"]))
    log = json.loads((run / train.RUN_FILE).read_text())["log"]
    assert log[-1]["epoch"] == 150

    before, after = tmp_path / "before.jsonl", tmp_path / "after.jsonl"
    reading = ["--data", str(data), "--max-new-tokens", "400", "--cpu"]
    read_local.read(
        read_local.parse_args([*reading, "--model", str(tiny_model), "--out", str(before)])
    )
    read_local.read(read_local.parse_args([*reading, "--adapter", str(run), "--out", str(after)]))

    cases = load_cases(data)
    untrained, trained = (
        compare.score(cases, load_readings(path), Decimal("0.80")) for path in (before, after)
    )
    assert len(untrained.right) == 0
    assert len(trained.right) == 2
    assert trained.cost_per_invoice


def test_training_and_reading_use_the_same_prompt(training_set: Path, tiny_model: Path) -> None:
    tokenizer = AutoTokenizer.from_pretrained(tiny_model)
    case = load_cases(training_set)[0]
    [example] = train.build_examples([case], training_set, tokenizer, max_tokens=4096)
    assert example["prompt"].endswith("<|im_start|>assistant\n<think>\n\n</think>\n\n")
    assert case.truth.invoice_number in example["prompt"]
    assert example["completion"].endswith("}<|im_end|>")


def test_too_long_invoices_stop_training_instead_of_being_cut(
    training_set: Path, tiny_model: Path
) -> None:
    tokenizer = AutoTokenizer.from_pretrained(tiny_model)
    with pytest.raises(SystemExit, match="9 of 9 invoices can't be used"):
        train.build_examples(load_cases(training_set), training_set, tokenizer, max_tokens=50)


@pytest.mark.parametrize("name", ["heldout", "practice", "attacks", "dev", "dev2", "final"])
def test_test_sets_cannot_be_trained_on(tmp_path: Path, name: str) -> None:
    with pytest.raises(SystemExit, match="is for testing"):
        train.load_training_cases(tmp_path / name)


def test_every_set_in_the_repository_is_blocked_from_training() -> None:
    sets = {folder.name for folder in run_round.DATA.iterdir() if folder.is_dir()}
    assert sets - {"train"} == train.NEVER_TRAIN_ON


def test_the_check_uses_vendors_the_model_never_saw(training_set: Path) -> None:
    trained, checked = train.split_by_vendor(load_cases(training_set), 0.05, seed=13)
    assert len(trained) + len(checked) == 9
    assert not {c.truth.vendor_name for c in trained} & {c.truth.vendor_name for c in checked}


def test_a_set_with_training_vendors_is_refused() -> None:
    with pytest.raises(SystemExit, match="2 vendors here were in the training data"):
        read_local.refuse_seen_vendors(
            [
                make_case(1, "BIRCH & CO"),
                make_case(2, "Birch and Co., Inc."),
                make_case(3, "Birchwood Co"),
            ],
            {"vendors": ["Birch & Co"]},
        )


def test_loading_a_model_does_not_download_speedups(
    tiny_model: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def download(*_: object, **__: object) -> None:
        raise AssertionError("tried to download a speed-up")

    monkeypatch.setattr("transformers.modeling_utils.kernelize", download)
    train.load_model(str(tiny_model))


def test_a_missing_gpu_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("torch.cuda.is_available", lambda: False)
    with pytest.raises(SystemExit, match="can't find an NVIDIA GPU"):
        train.train(train.parse_args(["--data", "x", "--out", "y"]))
    with pytest.raises(SystemExit, match="can't find an NVIDIA GPU"):
        read_local.read(read_local.parse_args(["--data", "x", "--out", "y"]))
