import asyncio
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import read_claude
from compare import FIELDS, likely_range, main, report, score
from conftest import make_case, write_set
from prompt import INSTRUCTIONS, answer, parse_answer, pdf_text
from readings import Reading, append_reading, load_readings, make_reading

from invoice_agent import reader, settings
from invoice_agent.models import InvoiceFields


def reading(
    case_id: str, fields: InvoiceFields | None, model: str = "opus", cost: str | None = "0.006"
) -> Reading:
    return Reading(
        model=model,
        case_id=case_id,
        fields=fields,
        problem=None if fields else "bad reply",
        seconds=2.0,
        cost_usd=Decimal(cost) if cost else None,
    )


def test_the_answer_keeps_its_values_and_writes_numbers_one_way() -> None:
    truth = make_case(4, "Birch & Co").truth
    text = answer(truth)
    assert parse_answer(text) == truth
    assert '"quantity":"4","unit_price":"2.50","amount":"10.00"' in text
    assert '"tax":"0.00"' in text


def test_the_answer_keeps_every_digit_that_matters() -> None:
    truth = make_case(4, "Birch & Co").truth
    line = truth.lines[0].model_copy(
        update={"quantity": Decimal("1200.125"), "unit_price": Decimal("0.0375")}
    )
    text = answer(truth.model_copy(update={"lines": [line]}))
    assert '"quantity":"1200.125","unit_price":"0.0375"' in text


def test_the_instructions_name_every_field_in_order() -> None:
    found = [re.search(rf"\b{name}\b", INSTRUCTIONS) for name in FIELDS]
    places = [match.start() for match in found if match]
    assert len(places) == len(FIELDS)
    assert places == sorted(places)


def test_pdf_text_keeps_a_row_on_one_line(tmp_path: Path) -> None:
    case = make_case(4, "Birch & Co")
    folder = write_set(tmp_path / "set", [case])
    text = pdf_text((folder / case.pdf).read_bytes())
    assert any(
        line.split() == ["Hex", "bolts", "4", "$2.50", "$10.00"] for line in text.split("\n")
    )


@pytest.mark.parametrize("reply", ["", "Sure! {}", '{"vendor_name": "Birch'])
def test_an_unusable_reply_is_a_miss_and_not_a_crash(reply: str) -> None:
    result = make_reading(model="m", case_id="t-1", reply=reply, seconds=1)
    assert result.fields is None
    assert result.problem


def test_the_misses_show_what_was_read_next_to_the_answer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [make_case(number, "Birch & Co") for number in (1, 2, 3)]
    folder = write_set(tmp_path / "set", cases)
    line = cases[1].truth.lines[0].model_copy(update={"quantity": Decimal("9")})
    wrong = cases[1].truth.model_copy(update={"po_number": None, "lines": [line]})
    readings = [
        reading("t-1", cases[0].truth),
        reading("t-2", wrong),
        make_reading(model="opus", case_id="t-3", reply='{"a": 1/2" bolt}', seconds=1),
    ]
    path = tmp_path / "readings.jsonl"
    path.write_text("".join(item.model_dump_json() + "\n" for item in readings))
    main(["--data", str(folder), "--misses", str(path)])
    listed = capsys.readouterr().out.split("Misses of opus")[1]
    assert "t-1" not in listed
    assert "t-2 po_number | read None | right PO-2" in listed
    assert "Hex bolts ; 9 ; 2.5000 ; 5.00" in listed
    assert '1/2" bolt' in listed


@pytest.mark.parametrize("name", ["dev2", "final", "heldout"])
def test_the_fair_sets_never_show_their_misses(tmp_path: Path, name: str) -> None:
    folder = write_set(tmp_path / name, [make_case(1, "Birch & Co")])
    with pytest.raises(SystemExit, match="stay closed"):
        main(["--data", str(folder), "--misses", str(tmp_path / "x.jsonl")])


def test_a_reply_with_unusual_line_breaks_can_be_loaded_again(tmp_path: Path) -> None:
    path = tmp_path / "readings.jsonl"
    reply = "one\u2028two\u0085three\r\nfour"
    saved = make_reading(model="m", case_id="t-1", reply=reply, seconds=1)
    append_reading(path, saved)
    append_reading(path, saved)
    assert load_readings(path) == [saved, saved]


def test_one_wrong_field_makes_the_invoice_wrong() -> None:
    cases = [make_case(n, "Birch & Co") for n in (1, 2, 3)]
    wrong_date = cases[1].truth.model_copy(update={"invoice_date": date(2026, 1, 1)})
    result = score(
        cases,
        [reading("t-1", cases[0].truth), reading("t-2", wrong_date), reading("t-3", None)],
        None,
    )
    assert result.right == {"t-1"}
    assert result.field_hits["invoice_date"] == 1
    assert result.field_hits["total"] == 2
    assert result.unusable == 1


def test_numbers_compare_by_value_and_spaces_are_forgiven() -> None:
    case = make_case(4, "Birch & Co")
    line = case.truth.lines[0].model_copy(update={"quantity": Decimal("4")})
    fields = case.truth.model_copy(update={"vendor_name": " Birch  & Co", "lines": [line]})
    assert score([case], [reading("t-4", fields)], None).right == {"t-4"}


def test_missing_or_extra_invoices_are_refused() -> None:
    cases = [make_case(1, "Birch & Co"), make_case(2, "Birch & Co")]
    with pytest.raises(SystemExit, match="exactly once"):
        score(cases, [reading("t-1", cases[0].truth)], None)


def test_costs() -> None:
    cases = [make_case(1, "Birch & Co"), make_case(2, "Birch & Co")]
    claude = [reading("t-1", cases[0].truth, cost="0.004"), reading("t-2", None, cost="0.002")]
    assert score(cases, claude, Decimal("1.80")).cost_per_invoice == Decimal("0.003")
    local = [reading(case.id, case.truth, cost=None) for case in cases]
    assert score(cases, local, None).cost_per_invoice is None
    assert score(cases, local, Decimal("1.80")).cost_per_invoice == Decimal("0.001")


def test_likely_range_matches_the_design() -> None:
    low, high = likely_range(57, 60)
    assert (round(low, 2), round(high, 2)) == (0.86, 0.98)


def test_the_report_compares_with_the_first_model() -> None:
    cases = [make_case(n, "Birch & Co") for n in (1, 2)]
    opus = score(cases, [reading(c.id, c.truth) for c in cases], None)
    haiku = score(
        cases,
        [
            reading("t-1", cases[0].truth, "haiku", "0.00015"),
            reading("t-2", None, "haiku", "0.00015"),
        ],
        None,
    )
    text = report([opus, haiku])
    assert "Accuracy: 50% of its score" in text
    assert "Cost: 2.5% of it" in text
    assert "Right only there: 1 invoices" in text


class FakeClaude:
    """Stands in for the Anthropic client. Tests never call the paid API."""

    def __init__(self, invoice: InvoiceFields, stop_reason: str = "end_turn") -> None:
        self.messages = self
        self.reply = json.dumps({"invoice": invoice.model_dump(mode="json"), "problem": None})
        self.stop_reason = stop_reason
        self.requests: list[dict[str, Any]] = []

    async def create(self, **request: Any) -> Any:
        self.requests.append(request)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.reply)],
            stop_reason=self.stop_reason,
            usage=SimpleNamespace(input_tokens=1500, output_tokens=200),
        )


@pytest.fixture(autouse=True)
def restore_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "MODEL", settings.MODEL)


def claude_run(data: Path, out: Path, client: Any, *options: str) -> None:
    args = read_claude.parse_args(["--data", str(data), "--out", str(out), *options])
    asyncio.run(read_claude.read(args, client))


def test_claude_is_read_by_the_agents_reader_and_resumes_without_paying_twice(
    tmp_path: Path,
) -> None:
    cases = [make_case(1, "Birch & Co"), make_case(2, "Birch & Co")]
    data, out = write_set(tmp_path / "set", cases), tmp_path / "opus.jsonl"
    client = FakeClaude(cases[0].truth)
    for _ in range(2):
        claude_run(data, out, client, "--model", "claude-opus-5-6")
    assert [request["system"] for request in client.requests] == [reader.SYSTEM] * 2
    result = score(cases, load_readings(out), None)
    assert result.right == {"t-1"}
    assert result.cost_per_invoice == Decimal("0.01")  # 1500 x $4 + 200 x $20, per million

    with pytest.raises(SystemExit, match="another model"):
        claude_run(data, out, client)


def test_paid_runs_are_small_unless_asked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [make_case(number, "Birch & Co") for number in range(1, 13)]
    data, out = write_set(tmp_path / "set", cases), tmp_path / "haiku.jsonl"
    client = FakeClaude(cases[0].truth)
    claude_run(data, out, client)
    assert [request["model"] for request in client.requests] == ["claude-haiku-5-5"] * 10

    with pytest.raises(SystemExit, match="exactly once"):
        main(["--data", str(data), str(out)])
    main(["--data", str(data), "--limit", "10", str(out)])
    assert "1 of 10" in capsys.readouterr().out


def test_the_dollar_limit_stops_a_run_and_counts_earlier_spending(tmp_path: Path) -> None:
    cases = [make_case(number, "Birch & Co") for number in range(1, 6)]
    data, out = write_set(tmp_path / "set", cases), tmp_path / "opus.jsonl"
    client = FakeClaude(cases[0].truth)
    options = ["--model", "claude-opus-5-6", "--max-cost", "0.02"]  # each invoice costs $0.01
    for _ in range(2):
        with pytest.raises(SystemExit, match=r"Stopped at \$0\.0200"):
            claude_run(data, out, client, *options)
    assert len(client.requests) == 2


def test_a_refusal_counts_as_a_miss_and_is_still_billed(tmp_path: Path) -> None:
    case = make_case(1, "Birch & Co")
    data, out = write_set(tmp_path / "set", [case]), tmp_path / "haiku.jsonl"
    claude_run(data, out, FakeClaude(case.truth, stop_reason="refusal"))
    [result] = load_readings(out)
    assert result.fields is None
    assert result.problem == "ModelError: stopped early: refusal"
    assert result.cost_usd == Decimal("0.00025")
