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
from readings import Reading, load_readings, make_reading

from invoice_agent.models import InvoiceFields


def reading(case_id: str, fields: InvoiceFields | None, model: str = "claude-opus-5-6") -> Reading:
    return Reading(
        model=model,
        case_id=case_id,
        fields=fields,
        problem=None if fields else "bad reply",
        seconds=2.0,
        input_tokens=1000,
        output_tokens=100,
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
    result = make_reading(
        model="m", case_id="t-1", reply=reply, seconds=1, input_tokens=1, output_tokens=1
    )
    assert result.fields is None
    assert result.problem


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
    case = make_case(1, "Birch & Co")
    claude = score([case], [reading("t-1", case.truth)], None)
    assert claude.cost_per_invoice == Decimal("0.006")  # 1000 x $4 + 100 x $20, per million
    local = [reading("t-1", case.truth, model="Qwen/Qwen3.5-4B")]
    assert score([case], local, None).cost_per_invoice is None
    assert score([case], local, Decimal("1.80")).cost_per_invoice == Decimal("0.001")


def test_likely_range_matches_the_design() -> None:
    low, high = likely_range(57, 60)
    assert (round(low, 2), round(high, 2)) == (0.86, 0.98)


def test_the_report_compares_with_the_first_model() -> None:
    cases = [make_case(n, "Birch & Co") for n in (1, 2)]
    opus = score(cases, [reading(c.id, c.truth) for c in cases], None)
    haiku = score(
        cases,
        [
            reading("t-1", cases[0].truth, "claude-haiku-5-5"),
            reading("t-2", None, "claude-haiku-5-5"),
        ],
        None,
    )
    text = report([opus, haiku])
    assert "Accuracy: 50% of its score" in text
    assert "Cost: 2.5% of it" in text
    assert "Right only there: 1 invoices" in text


class FakeClaude:
    """Stands in for the Anthropic client. Tests never call the paid API."""

    def __init__(self, reply: str, stop_reason: str = "end_turn") -> None:
        self.messages = self
        self.reply, self.stop_reason = reply, stop_reason
        self.requests: list[dict[str, Any]] = []

    def create(self, **request: Any) -> Any:
        self.requests.append(request)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.reply)],
            stop_reason=self.stop_reason,
            usage=SimpleNamespace(input_tokens=1500, output_tokens=200),
        )


def test_claude_readings_resume_without_paying_twice(tmp_path: Path) -> None:
    cases = [make_case(1, "Birch & Co"), make_case(2, "Birch & Co")]
    data, out = write_set(tmp_path / "set", cases), tmp_path / "opus.jsonl"
    args = read_claude.parse_args(
        ["--data", str(data), "--out", str(out), "--model", "claude-opus-5-6"]
    )
    client: Any = FakeClaude(answer(cases[0].truth))
    read_claude.read(args, client)
    read_claude.read(args, client)
    assert len(client.requests) == 2
    assert client.requests[0]["messages"][0]["content"][0]["type"] == "document"
    assert [r.fields is not None for r in load_readings(out)] == [True, True]
    assert score(cases, load_readings(out), None).cost_per_invoice == Decimal("0.01")

    args.model = "claude-haiku-5-5"
    with pytest.raises(SystemExit, match="another model"):
        read_claude.read(args, client)


def test_paid_runs_are_small_unless_asked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = [make_case(number, "Birch & Co") for number in range(1, 13)]
    data, out = write_set(tmp_path / "set", cases), tmp_path / "haiku.jsonl"
    client: Any = FakeClaude(answer(cases[0].truth))
    read_claude.read(read_claude.parse_args(["--data", str(data), "--out", str(out)]), client)
    assert [request["model"] for request in client.requests] == ["claude-haiku-5-5"] * 10

    with pytest.raises(SystemExit, match="exactly once"):
        main(["--data", str(data), str(out)])
    main(["--data", str(data), "--limit", "10", str(out)])
    assert "1 of 10" in capsys.readouterr().out


def test_a_refusal_counts_as_a_miss_and_is_still_billed(tmp_path: Path) -> None:
    case = make_case(1, "Birch & Co")
    pdf = (write_set(tmp_path / "set", [case]) / case.pdf).read_bytes()
    client: Any = FakeClaude("", stop_reason="refusal")
    result = read_claude.read_one(client, "claude-opus-5-6", "m", case.id, pdf, "text")
    assert (result.fields, result.problem) == (None, "stopped: refusal")
    assert result.input_tokens == 1500
