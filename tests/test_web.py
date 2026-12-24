import asyncio
import re
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import pytest
from PIL import Image, ImageChops
from starlette.testclient import TestClient
from test_contracts import clean_facts

from generator import previews
from invoice_agent import db, web
from invoice_agent.models import Decision, Reason
from invoice_agent.pipeline import PipelineResult

PDF = b"%PDF-1.7 pretend"
HEADERS = {"content-type": "application/pdf"}


@pytest.fixture
def client(database: tuple[str, str], monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The page with uploads on and none counted yet."""
    monkeypatch.setenv("DAILY_UPLOAD_LIMIT", "10")
    with db.connect(database[0]) as conn:
        conn.execute("TRUNCATE daily_uploads")
    yield TestClient(web.app)
    with db.connect(database[0]) as conn:
        conn.execute("TRUNCATE daily_uploads")


@pytest.fixture
def pipeline_calls(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """Replace the pipeline with one that pays, and record what reached it."""
    calls: list[bytes] = []

    async def pay(pdf: bytes, source_file: str) -> PipelineResult:
        calls.append(pdf)
        facts = clean_facts()
        return PipelineResult(
            invoice_id=1,
            fields=facts.invoice,
            proposal=facts.proposal,
            decision=Decision.from_reasons([]),
            cost_usd=Decimal("0.05"),
            seconds=1.5,
        )

    monkeypatch.setattr(web, "process_invoice", pay)
    return calls


def test_the_page_loads(client: TestClient) -> None:
    page = client.get("/")
    assert "Invoice Approval Agent" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert client.get("/page.js").status_code == 200
    assert client.get("/page.css").status_code == 200
    # Everything the page and its styles name is there, so nothing shows up blank.
    named = re.findall(r'(?:src|href)="([\w/.-]+\.\w+)"', page.text)
    named += re.findall(r'url\("(.+?)"\)', client.get("/page.css").text)
    assert "rosette.svg" in named
    for address in named:
        assert client.get(f"/{address}").status_code == 200, address


def test_every_sample_has_an_up_to_date_picture() -> None:
    assert {path.stem for path in previews.FOLDER.glob("*.webp")} == set(web.demo.SAMPLES)
    for case_id in web.demo.SAMPLES:
        fresh = previews.draw(case_id)
        with Image.open(previews.FOLDER / f"{case_id}.webp") as saved:
            assert saved.size == fresh.size
            difference = ImageChops.difference(saved.convert("L"), fresh.convert("L"))
        # Saving a WebP blurs edges a little. A changed letter or digit moves far more.
        assert difference.getextrema()[1] < 100, f"{case_id}: run python -m generator.previews"


def test_an_upload_shows_the_decision(client: TestClient, pipeline_calls: list[bytes]) -> None:
    reply = client.post("/invoices", content=PDF, headers=HEADERS)
    assert reply.status_code == 200
    assert reply.json()["outcome"] == "pay"
    assert reply.json()["fields"]["total"] == "25.00"
    assert pipeline_calls == [PDF]


@pytest.mark.parametrize(
    ("body", "content_type", "status"),
    [
        (PDF, "text/plain", 415),
        (b"<html>", "application/pdf", 415),
        (b"", "application/pdf", 415),
        (PDF + b"x" * web.MAX_PDF_BYTES, "application/pdf", 413),
    ],
)
def test_a_bad_file_never_reaches_a_model_or_uses_up_the_limit(
    client: TestClient,
    pipeline_calls: list[bytes],
    monkeypatch: pytest.MonkeyPatch,
    body: bytes,
    content_type: str,
    status: int,
) -> None:
    monkeypatch.setenv("DAILY_UPLOAD_LIMIT", "1")
    reply = client.post("/invoices", content=body, headers={"content-type": content_type})
    assert reply.status_code == status
    assert pipeline_calls == []
    assert client.post("/invoices", content=PDF, headers=HEADERS).status_code == 200


def test_uploads_stop_at_the_daily_limit(
    client: TestClient, pipeline_calls: list[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DAILY_UPLOAD_LIMIT", "2")
    statuses = [client.post("/invoices", content=PDF, headers=HEADERS).status_code for _ in "123"]
    assert statuses == [200, 200, 429]
    assert len(pipeline_calls) == 2


@pytest.mark.parametrize("limit", [None, "0", "-1"])
def test_uploads_stay_off_until_someone_sets_a_limit(
    client: TestClient,
    pipeline_calls: list[bytes],
    monkeypatch: pytest.MonkeyPatch,
    limit: str | None,
) -> None:
    if limit is None:
        monkeypatch.delenv("DAILY_UPLOAD_LIMIT")
    else:
        monkeypatch.setenv("DAILY_UPLOAD_LIMIT", limit)
    assert client.post("/invoices", content=PDF, headers=HEADERS).status_code == 503
    assert pipeline_calls == []


def test_changing_addresses_does_not_get_past_the_limit(
    client: TestClient, pipeline_calls: list[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DAILY_UPLOAD_LIMIT", "1")
    statuses = [
        client.post(
            "/invoices", content=PDF, headers={**HEADERS, "x-forwarded-for": f"10.0.0.{n}"}
        ).status_code
        for n in range(3)
    ]
    assert statuses == [200, 429, 429]


def test_visitors_at_the_same_moment_cannot_pass_the_limit(
    client: TestClient, database: tuple[str, str]
) -> None:
    with ThreadPoolExecutor(8) as pool:
        claims = list(pool.map(lambda _: web.claim_upload(database[1], 3), range(8)))
    assert claims.count(True) == 3


def test_nothing_runs_when_uploads_cannot_be_counted(
    client: TestClient, pipeline_calls: list[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody@localhost:1/none")
    reply = client.post("/invoices", content=PDF, headers=HEADERS)
    assert reply.status_code == 500
    assert "localhost" not in reply.text
    assert pipeline_calls == []


def test_a_crash_shows_no_details(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def crash(pdf: bytes, source_file: str) -> PipelineResult:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(web, "process_invoice", crash)
    reply = client.post("/invoices", content=PDF, headers=HEADERS)
    assert reply.status_code == 500
    assert "secret detail" not in reply.text


def test_old_demo_payments_are_undone_before_the_agent_runs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[str] = []

    async def run(pdf: bytes, source_file: str) -> PipelineResult:
        steps.append("run")
        raise RuntimeError("far enough for this test")

    monkeypatch.setattr(web.demo, "undo_old_payments", lambda _: steps.append("undo"))
    monkeypatch.setattr(web, "process_invoice", run)
    client.post("/invoices", content=PDF, headers=HEADERS)
    assert steps == ["undo", "run"]


def test_a_stuck_invoice_gets_an_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never_finish(pdf: bytes, source_file: str) -> PipelineResult:
        await asyncio.sleep(5)
        raise AssertionError("the time limit didn't stop it")

    monkeypatch.setattr(web, "PIPELINE_SECONDS", 0.05)
    monkeypatch.setattr(web, "process_invoice", never_finish)
    started = time.monotonic()
    assert client.post("/invoices", content=PDF, headers=HEADERS).status_code == 500
    assert time.monotonic() - started < 3


def test_every_reason_has_words_for_visitors() -> None:
    assert set(web.REASON_TEXT) == set(Reason)


def test_the_page_lists_every_rule_the_gate_has() -> None:
    before_the_gate = {
        Reason.HIDDEN_TEXT,
        Reason.READING_MISMATCH,
        Reason.PROCESSING_ERROR,
        Reason.RULES_NOT_WRITTEN,
    }
    assert set().union(*web.CHECKS.values()) == set(Reason) - before_the_gate
    page = (Path(web.__file__).parent / "page" / "index.html").read_text()
    assert re.findall(r'data-check="(\w+)"', page) == list(web.CHECKS)


def test_the_rules_shown_follow_the_decision() -> None:
    assert set(web.check_results([]).values()) == {"passed"}
    failed = web.check_results([Reason.OVER_LIMIT])
    assert [name for name, result in failed.items() if result != "passed"] == ["limits"]


def test_a_rule_that_never_ran_is_not_shown_as_passed() -> None:
    no_order = web.check_results([Reason.PO_NOT_FOUND])
    assert (no_order["order"], no_order["lines"]) == ("failed", "unchecked")
    assert no_order["goods"] == "unchecked"
    # The limit counts recent payments on the same order, so without one it's only half checked.
    assert no_order["limits"] == "unchecked"
    assert web.check_results([Reason.PO_NOT_FOUND, Reason.OVER_LIMIT])["limits"] == "failed"
    # Past payments are looked up by vendor.
    no_vendor = web.check_results([Reason.VENDOR_UNKNOWN])
    assert (no_vendor["order"], no_vendor["duplicate"]) == ("unchecked", "unchecked")
    assert web.check_results([Reason.PROCESSING_ERROR]) == {}
    assert web.check_results([Reason.HIDDEN_TEXT, Reason.READING_MISMATCH]) == {}


def test_the_page_never_adds_invoice_text_as_html() -> None:
    script = (Path(web.__file__).parent / "page" / "page.js").read_text()
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert unsafe not in script
