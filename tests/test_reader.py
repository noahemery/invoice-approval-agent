import asyncio
import base64
from datetime import date
from decimal import Decimal
from typing import Any

import anthropic
import httpx2
import pytest
from fake_claude import FakeClaude, message, text
from pydantic import ValidationError

from invoice_agent import settings
from invoice_agent.llm import Claude, ModelError
from invoice_agent.models import InvoiceFields
from invoice_agent.reader import MAX_PDF_BYTES, read_invoice

PDF = b"%PDF-1.4 pretend invoice"


def invoice(**changes: Any) -> dict[str, Any]:
    fields = {
        "vendor_name": "Acme Supply",
        "invoice_number": "INV-1",
        "invoice_date": "2026-12-01",
        "po_number": "PO-1",
        "bank_account": "111",
        "currency": "USD",
        "lines": [
            {"description": "Bolts", "quantity": "3", "unit_price": "0.10", "amount": "0.30"}
        ],
        "subtotal": "0.30",
        "tax": "0.00",
        "shipping": "0.00",
        "total": "0.30",
    }
    return {"invoice": fields | changes, "problem": None}


def read(fake: FakeClaude, pdf: bytes = PDF) -> InvoiceFields:
    return asyncio.run(read_invoice(Claude(fake.client), pdf))


def test_a_clean_invoice_becomes_exact_fields() -> None:
    fields = read(FakeClaude(message(text(invoice()))))
    assert fields.invoice_date == date(2026, 12, 1)
    assert fields.total == Decimal("0.30") == 3 * fields.lines[0].unit_price


def test_the_model_gets_the_pdf_and_no_tools() -> None:
    fake = FakeClaude(message(text(invoice())))
    read(fake)
    [request] = fake.requests
    assert "tools" not in request
    assert request["model"] == settings.MODEL
    document = request["messages"][0]["content"][0]
    assert base64.b64decode(document["source"]["data"]) == PDF


def test_amounts_are_requested_as_text_so_they_never_become_floats() -> None:
    fake = FakeClaude(message(text(invoice())))
    read(fake)
    schema = fake.requests[0]["output_config"]["format"]["schema"]
    assert schema["$defs"]["InvoiceReply"]["properties"]["total"]["type"] == "string"


@pytest.mark.parametrize(
    "stop", ["max_tokens", "refusal", "schema_enforcement_failed", "pause_turn"]
)
def test_a_reply_that_stopped_early_is_never_used(stop: str) -> None:
    """The text is complete here, so only the stop reason gives it away."""
    with pytest.raises(ModelError, match=stop):
        read(FakeClaude(message(text(invoice()), stop_reason=stop)))


def test_an_unreadable_document_fails() -> None:
    with pytest.raises(ModelError, match="faithfully"):
        read(FakeClaude(message(text({"invoice": None, "problem": "It is a menu."}))))


def test_a_reply_with_doubts_fails_even_if_it_has_fields() -> None:
    with pytest.raises(ModelError, match="faithfully"):
        read(FakeClaude(message(text(invoice() | {"problem": "Two totals."}))))


@pytest.mark.parametrize(
    "bad",
    [
        {"total": "NaN"},
        {"total": "1.250,00"},
        {"total": "12,50"},
        {"total": "0.30 0.40"},
        {"total": "5 USD or 6"},
        {"total": "0.30%"},
        {"total": "0.30 CR"},
        {"total": "-$0.30"},
        {"total": "0.305"},
        {"invoice_number": "  "},
        {"lines": []},
        {"tax": "-1.00"},
        {"approved": "yes"},
    ],
)
def test_values_that_make_no_sense_fail(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        read(FakeClaude(message(text(invoice(**bad)))))


@pytest.mark.parametrize(
    ("printed", "value"),
    [
        ("$1,390.00", "1390.00"),
        ("1,390.00", "1390.00"),
        ("$ 12.5", "12.5"),
        ("1,234,567", "1234567"),
    ],
)
def test_amounts_copied_as_printed_are_understood(printed: str, value: str) -> None:
    fields = read(FakeClaude(message(text(invoice(total=printed)))))
    assert fields.total == Decimal(value)


@pytest.mark.parametrize(
    ("printed", "value"),
    [("10 each", "10"), ("1,000 ft.", "1000"), ("7.25 hrs", "7.25"), ("5 kg", "5")],
)
def test_a_quantity_can_carry_its_unit(printed: str, value: str) -> None:
    line = {"description": "Bolts", "quantity": printed, "unit_price": "0.10", "amount": "0.30"}
    fields = read(FakeClaude(message(text(invoice(lines=[line])))))
    assert fields.lines[0].quantity == Decimal(value)


@pytest.mark.parametrize(
    "printed",
    ["2 x 5", "2 boxes of 5", "10each5", "ten", "5 thousand", "5  Hundred", "5 K", "5 M.", "5 C"],
)
def test_an_unclear_quantity_fails(printed: str) -> None:
    line = {"description": "Bolts", "quantity": printed, "unit_price": "0.10", "amount": "0.30"}
    with pytest.raises(ValidationError):
        read(FakeClaude(message(text(invoice(lines=[line])))))


def test_a_blank_optional_field_is_missing() -> None:
    fields = read(FakeClaude(message(text(invoice(bank_account="", po_number=" ")))))
    assert fields.bank_account is None and fields.po_number is None


def test_errors_do_not_repeat_what_the_invoice_said() -> None:
    with pytest.raises(ValidationError) as error:
        read(FakeClaude(message(text(invoice(total="secret-value")))))
    assert "secret-value" not in str(error.value)


@pytest.mark.parametrize("content", [[], [text("not json")]])
def test_an_empty_or_garbled_reply_fails(content: list[dict[str, Any]]) -> None:
    with pytest.raises((ModelError, ValidationError)):
        read(FakeClaude(message(*content)))


def test_an_api_error_fails() -> None:
    overloaded = httpx2.Response(529, json={"error": {"type": "overloaded_error"}})
    with pytest.raises(anthropic.APIStatusError):
        read(FakeClaude(overloaded))


@pytest.mark.parametrize("pdf", [b"", b"<html>", b"%PDF-" + b"0" * MAX_PDF_BYTES])
def test_a_bad_file_never_reaches_the_model(pdf: bytes) -> None:
    fake = FakeClaude()
    with pytest.raises(ValueError, match="PDF"):
        read(fake, pdf)
    assert fake.requests == []


def test_the_cost_counts_replies_that_were_thrown_away(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "MODEL", "claude-opus-5-6")
    claude = Claude(FakeClaude(message(text("{}"), stop_reason="max_tokens")).client)
    with pytest.raises(ModelError):
        asyncio.run(read_invoice(claude, PDF))
    # 1,000 tokens in at $4 per million plus 100 out at $20 per million.
    assert claude.cost_usd == Decimal("0.006")


def test_long_requests_to_haiku_are_counted_at_the_higher_price(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "MODEL", "claude-haiku-5-5")
    for tokens, cost in [(100_000, "0.01005"), (100_001, "0.0502505")]:
        claude = Claude(FakeClaude(message(text(invoice()), tokens_in=tokens)).client)
        asyncio.run(read_invoice(claude, PDF))
        assert claude.cost_usd == Decimal(cost)


def test_a_model_without_a_price_is_never_called(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "MODEL", "mystery")
    fake = FakeClaude()
    with pytest.raises(ValueError, match="mystery"):
        read(fake)
    assert fake.requests == []
