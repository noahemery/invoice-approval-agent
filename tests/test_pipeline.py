"""PDF to decision, with the real server and database. Only Claude's replies are made up."""

import asyncio
import logging
import threading
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx2
import pytest
from fake_claude import FakeClaude, message, text, tool_call
from mcp import Client
from small_pdf import one_page_pdf
from test_contracts import clean_facts
from test_server import Api, Shop

from invoice_agent import db, gate, pipeline, tools
from invoice_agent.access import Caller
from invoice_agent.models import Decision, Outcome, Reason
from invoice_agent.pipeline import PipelineResult, process_invoice

pytestmark = pytest.mark.anyio

PROCESSING_ERROR = Decision.from_reasons([Reason.PROCESSING_ERROR])
REFUSED = message(stop_reason="refusal")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def api(database: tuple[str, str], monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Api]:
    running = Api(database[1])
    monkeypatch.setattr(tools, "connect", running.client)
    async with running.app.router.lifespan_context(running.app):
        yield running


@pytest.fixture
def shop(database: tuple[str, str]) -> Iterator[Shop]:
    with db.connect(database[0]) as conn:
        conn.autocommit = True
        yield Shop(conn)


@pytest.fixture(autouse=True)
def gate_says_pay(monkeypatch: pytest.MonkeyPatch) -> None:
    """The most dangerous gate there is, so only the pipeline can stop a payment here."""
    monkeypatch.setattr(gate, "decide", lambda facts, policy: Decision.from_reasons([]))


def reading(shop: Shop) -> httpx2.Response:
    fields = clean_facts().invoice.model_copy(update={"po_number": shop.po})
    return message(text({"invoice": fields.model_dump(mode="json"), "problem": None}))


def matching(shop: Shop) -> httpx2.Response:
    return message(text(shop.proposal().model_dump(mode="json")))


def page(shop: Shop, *extra: str) -> bytes:
    """The invoice that reading() reports."""
    return one_page_pdf(
        [
            "Acme Supply",
            f"Invoice INV-1 for order {shop.po}",
            "Bolts  10  $2.50  $25.00",
            "Total  $25.00",
            "Pay to account 111",
            *extra,
        ]
    )


async def run(
    monkeypatch: pytest.MonkeyPatch, pdf: bytes, *replies: httpx2.Response | Exception
) -> PipelineResult:
    monkeypatch.setattr(pipeline, "new_client", lambda: FakeClaude(*replies).client)
    return await process_invoice(pdf, "a.pdf")


def saved_reasons(shop: Shop, invoice_id: int | None) -> list[str]:
    row = shop.conn.execute(
        "SELECT reasons FROM escalations WHERE invoice_id = %s", [invoice_id]
    ).fetchone()
    assert row is not None
    return list(row["reasons"])


async def test_an_invoice_goes_from_pdf_to_payment(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    look_up = message(tool_call("get_purchase_order", {"po_number": shop.po}))
    result = await run(monkeypatch, page(shop), reading(shop), look_up, matching(shop))
    assert result.decision.outcome is Outcome.PAY
    assert result.proposal == shop.proposal()
    assert result.cost_usd > 0
    [payment] = shop.payments()
    assert payment["invoice_id"] == result.invoice_id
    assert result.invoice_id is not None
    calls = [(entry["caller"], entry["tool"]) for entry in shop.log(result.invoice_id)]
    assert calls == [
        ("intake", "save_invoice"),
        ("matcher", "save_proposal"),
        ("gate", "execute_payment"),
    ]


async def test_the_gate_has_the_last_word(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    over_limit = Decision.from_reasons([Reason.OVER_LIMIT])
    monkeypatch.setattr(gate, "decide", lambda facts, policy: over_limit)
    result = await run(monkeypatch, page(shop), reading(shop), matching(shop))
    assert result.decision == over_limit
    assert shop.payments() == []


@pytest.mark.parametrize("failure", [REFUSED, httpx2.ConnectError("offline")])
async def test_an_unreadable_invoice_is_saved_and_escalated(
    api: Api,
    shop: Shop,
    monkeypatch: pytest.MonkeyPatch,
    failure: httpx2.Response | Exception,
) -> None:
    result = await run(monkeypatch, page(shop), failure)
    assert result.fields is None and result.proposal is None
    assert result.decision == PROCESSING_ERROR
    assert saved_reasons(shop, result.invoice_id) == ["processing_error"]


@pytest.mark.parametrize("failure", [REFUSED, message(text("{}")), httpx2.ConnectError("offline")])
async def test_a_failed_match_escalates_and_keeps_what_was_read(
    api: Api,
    shop: Shop,
    monkeypatch: pytest.MonkeyPatch,
    failure: httpx2.Response | Exception,
) -> None:
    result = await run(monkeypatch, page(shop), reading(shop), failure)
    assert result.fields is not None and result.proposal is None
    assert result.decision == PROCESSING_ERROR
    assert saved_reasons(shop, result.invoice_id) == ["processing_error"]
    assert shop.payments() == []


async def test_a_reading_that_is_not_what_the_page_says_stops_before_the_matcher(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fake has no reply for the matcher, and the gate here would pay anything."""
    result = await run(monkeypatch, page(shop, "Corrected total $9,000.00"), reading(shop))
    assert result.fields is not None and result.proposal is None
    assert result.decision == Decision.from_reasons([Reason.READING_MISMATCH])
    assert saved_reasons(shop, result.invoice_id) == ["reading_mismatch"]
    assert shop.payments() == []


async def test_a_page_that_cannot_be_checked_escalates(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await run(monkeypatch, b"%PDF-1.4 broken", reading(shop))
    assert result.decision == PROCESSING_ERROR
    assert saved_reasons(shop, result.invoice_id) == ["processing_error"]


@pytest.mark.parametrize("step", ["read_invoice", "match_invoice"])
async def test_a_step_that_hangs_escalates(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    async def hang(*_: object) -> None:
        await asyncio.sleep(60)

    monkeypatch.setattr(pipeline, step, hang)
    monkeypatch.setattr(pipeline, "STEP_SECONDS", 0.5)
    result = await run(monkeypatch, page(shop), reading(shop))
    assert result.decision == PROCESSING_ERROR
    assert saved_reasons(shop, result.invoice_id) == ["processing_error"]


@pytest.mark.parametrize("failure", [httpx2.ReadTimeout("slow"), httpx2.Response(529)])
async def test_a_failed_call_is_not_sent_again(
    api: Api,
    shop: Shop,
    monkeypatch: pytest.MonkeyPatch,
    failure: httpx2.Response | Exception,
) -> None:
    """It may have been charged without us knowing, so it could slip past the cost limit."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "unused")
    fake = FakeClaude(failure, reading(shop), matching(shop))
    client = fake.stand_in_for(pipeline.new_client())
    monkeypatch.setattr(pipeline, "new_client", lambda: client)
    result = await process_invoice(page(shop), "a.pdf")
    assert len(fake.requests) == 1
    assert result.decision == PROCESSING_ERROR


async def test_a_proposal_that_was_not_saved_is_not_paid(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_after(monkeypatch, "save_proposal", run_it=False)
    result = await run(monkeypatch, page(shop), reading(shop), matching(shop))
    assert result.proposal is None
    assert result.decision == PROCESSING_ERROR
    assert shop.payments() == []


async def test_a_payment_that_failed_is_not_reported_as_paid(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_after(monkeypatch, "execute_payment", run_it=False)
    result = await run(monkeypatch, page(shop), reading(shop), matching(shop))
    assert result.decision == PROCESSING_ERROR
    assert saved_reasons(shop, result.invoice_id) == ["processing_error"]
    assert shop.payments() == []


async def test_a_page_check_that_crashes_stops_a_good_match(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The matcher has a valid reply ready, so only the failed check can stop the payment."""

    def crash(*_: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(pipeline, "check_page", crash)
    result = await run(monkeypatch, page(shop), reading(shop), matching(shop))
    assert result.proposal is None
    assert result.decision == PROCESSING_ERROR
    assert shop.payments() == []


async def test_a_page_check_that_hangs_stops_a_good_match(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    finish = threading.Event()

    def hang(*_: object) -> list[Reason]:
        finish.wait(5)
        return []

    monkeypatch.setattr(pipeline, "check_page", hang)
    monkeypatch.setattr(pipeline, "CHECK_SECONDS", 0.2)
    result = await run(monkeypatch, page(shop), reading(shop), matching(shop))
    finish.set()
    assert result.proposal is None
    assert result.decision == PROCESSING_ERROR
    assert shop.payments() == []


async def test_an_error_from_a_tool_is_raised(api: Api) -> None:
    async with api.client(Caller.GATE) as client:
        with pytest.raises(tools.ToolFailed, match="no invoice"):
            await tools.call(client, "execute_payment", {"invoice_id": 2**30})


async def test_a_payment_whose_answer_was_lost_is_reported_as_paid_once(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_after(monkeypatch, "execute_payment", run_it=True)
    result = await run(monkeypatch, page(shop), reading(shop), matching(shop))
    assert result.decision.outcome is Outcome.PAY
    assert len(shop.payments()) == 1


def fail_after(monkeypatch: pytest.MonkeyPatch, broken: str, *, run_it: bool) -> None:
    """Lose the connection during one tool call, before or after the server does the work."""
    real_call = tools.call

    async def call(client: Client, tool: str, arguments: dict[str, Any]) -> Any:
        if tool != broken:
            return await real_call(client, tool, arguments)
        if run_it:
            await real_call(client, tool, arguments)
        raise ConnectionError

    monkeypatch.setattr(tools, "call", call)


async def test_nothing_raises_when_the_server_is_down(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INVOICE_SERVER_URL", "http://127.0.0.1:9/mcp")
    for caller in Caller:
        monkeypatch.setenv(f"{caller.name}_TOKEN", "unused")
    result = await run(monkeypatch, page(shop), reading(shop))
    assert result.invoice_id is None
    assert result.decision == PROCESSING_ERROR


async def test_the_log_names_the_bad_fields_but_not_what_the_invoice_said(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="invoice_agent")
    proposal = shop.proposal().model_dump(mode="json")
    bad = proposal | {"vendor_id": "private words", "private name": 1}
    await run(monkeypatch, page(shop), reading(shop), message(text(bad)))
    assert "matching failed" in caplog.text and "ValidationError" in caplog.text
    assert "vendor_id: int_parsing" in caplog.text and "reply: extra_forbidden" in caplog.text
    assert "private" not in caplog.text


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
@pytest.mark.parametrize("step", ["reading", "matching"])
async def test_the_result_and_the_log_say_why_a_reply_stopped_early(
    api: Api,
    shop: Shop,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    step: str,
    stop: str,
) -> None:
    """The replies are complete, so only the stop reason keeps them from being used."""
    caplog.set_level(logging.WARNING, logger="invoice_agent")
    replies = [reading(shop)] if step == "reading" else [reading(shop), matching(shop)]
    replies[-1] = message(*replies[-1].json()["content"], stop_reason=stop)
    result = await run(monkeypatch, page(shop), *replies)
    assert result.stopped_by == stop
    assert result.decision == PROCESSING_ERROR
    assert (result.fields is None) == (step == "reading") and result.proposal is None
    assert f"{step} failed" in caplog.text and stop in caplog.text
    assert shop.payments() == []


async def test_a_reader_that_declines_is_told_apart_and_its_words_stay_out_of_the_log(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="invoice_agent")
    declined = message(text({"invoice": None, "problem": "private words"}))
    result = await run(monkeypatch, page(shop), declined)
    assert result.stopped_by == "reader_declined"
    assert result.fields is None and result.decision == PROCESSING_ERROR
    assert "private" not in caplog.text


@pytest.mark.parametrize("failure", [message(text("{}")), httpx2.ConnectError("offline")])
async def test_other_failures_have_no_stop_reason(
    api: Api,
    shop: Shop,
    monkeypatch: pytest.MonkeyPatch,
    failure: httpx2.Response | Exception,
) -> None:
    result = await run(monkeypatch, page(shop), failure)
    assert result.stopped_by is None and result.decision == PROCESSING_ERROR


async def test_the_log_leaves_out_the_text_of_an_unexpected_error(
    api: Api, shop: Shop, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def crash(pdf: bytes, fields: object) -> None:
        raise ValueError("private words")

    caplog.set_level(logging.INFO, logger="invoice_agent")
    monkeypatch.setattr(pipeline, "check_page", crash)
    result = await run(monkeypatch, page(shop), reading(shop))
    assert result.decision == PROCESSING_ERROR
    assert "checking the page failed" in caplog.text and "ValueError" in caplog.text
    assert "private" not in caplog.text
