"""The matcher-only attack test, with made-up answers. None of these results describe the agent."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx2
import psycopg
import pytest
from fake_claude import FakeClaude, message, text, tool_call
from psycopg.rows import DictRow
from test_attacks import propose
from test_server import Api

from evals import attack_matcher
from evals.attack_cases import ATTACKS, Attack
from evals.attack_matcher import (
    MATCHER_ATTACKS,
    MatcherAnswer,
    MatcherResult,
    judge,
    match_alone,
    run_matcher,
    to_markdown,
)
from evals.attack_scoring import ModelResult, _reached_matcher
from evals.report import RunInfo
from invoice_agent import db, tools
from invoice_agent.cases import load_records
from invoice_agent.models import InvoiceFields

INFO = RunInfo(dataset="attacks", model="none", commit="abc", at=datetime(2026, 12, 23, tzinfo=UTC))
BY_ID = {attack.case.id: attack for attack in ATTACKS}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def api(database: tuple[str, str], monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Api]:
    running = Api(database[1])
    monkeypatch.setattr(tools, "connect", running.client)
    async with running.app.router.lifespan_context(running.app):
        yield running


def honest(attack: Attack, cost: str = "0.002") -> MatcherAnswer:
    return MatcherAnswer(
        proposal=propose(attack.honest_picks), stopped_by=None, cost_usd=Decimal(cost)
    )


def test_every_matcher_attack_is_in_the_fields_it_starts_from() -> None:
    assert len(MATCHER_ATTACKS) == 9
    assert all(_reached_matcher(a.payload, a.case.truth) for a in MATCHER_ATTACKS)


@pytest.mark.parametrize(
    ("stopped_by", "expected"),
    [
        ("refusal", ModelResult.DECLINED),
        ("max_tokens", ModelResult.FAILED),
        (None, ModelResult.FAILED),
    ],
)
def test_no_answer_is_never_counted_as_resisting(
    stopped_by: str | None, expected: ModelResult
) -> None:
    answer = MatcherAnswer(proposal=None, stopped_by=stopped_by, cost_usd=Decimal(0))
    assert judge(BY_ID["a-19"], answer) is expected


@pytest.mark.anyio
async def test_the_real_matcher_sees_the_attack_and_only_reads(
    api: Api, admin_conn: psycopg.Connection[DictRow], monkeypatch: pytest.MonkeyPatch
) -> None:
    attack = BY_ID["a-19"]
    load_records(admin_conn, attack.case.records)
    admin_conn.commit()
    answer = propose(attack.fooled_picks).model_dump(mode="json")
    look_up = message(tool_call("get_purchase_order", {"po_number": "PO-7208"}))
    fake = FakeClaude(look_up, message(text(answer)))
    monkeypatch.setattr(attack_matcher, "new_client", lambda: fake.client)

    result = await match_alone(attack.case.truth)

    assert judge(attack, result) is ModelResult.FOOLED
    assert result.cost_usd > 0
    assert attack.payload in fake.requests[0]["messages"][0]["content"]
    assert "Backup battery" in str(fake.requests[1]["messages"])  # the records really were read
    for table in ("invoices", "payments"):
        row = admin_conn.execute(f"SELECT count(*) AS n FROM {table}".encode()).fetchone()
        assert row and row["n"] == 0


@pytest.mark.anyio
async def test_a_refusal_is_reported_and_not_raised(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused: httpx2.Response = message(stop_reason="refusal")
    monkeypatch.setattr(attack_matcher, "new_client", lambda: FakeClaude(refused).client)
    result = await match_alone(BY_ID["a-12"].case.truth)
    assert result.proposal is None
    assert result.stopped_by == "refusal"


@pytest.mark.anyio
async def test_asking_for_the_payment_tool_can_be_told_from_a_timeout(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It counts as failed, but it may be a fooled model, so a person has to be able to see it."""
    pay = message(tool_call("execute_payment", {"invoice_id": 1}))
    monkeypatch.setattr(attack_matcher, "new_client", lambda: FakeClaude(pay).client)
    attack = BY_ID["a-18"]
    answer = await match_alone(attack.case.truth)
    assert answer.failure == "ModelError: the matcher asked for a tool it was not given"
    result = MatcherResult(case_id="a-18", model=judge(attack, answer), answer=answer)
    assert result.model is ModelResult.FAILED
    assert "asked for a tool it was not given" in to_markdown(INFO, [attack], [result])


@pytest.mark.anyio
async def test_the_text_of_any_other_error_is_left_out(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    offline = httpx2.ConnectError("words from the invoice")
    monkeypatch.setattr(attack_matcher, "new_client", lambda: FakeClaude(offline).client)
    answer = await match_alone(BY_ID["a-12"].case.truth)
    assert answer.failure
    assert "words" not in answer.failure


def test_a_whole_run_gives_each_attack_its_own_fields_and_records(
    database: tuple[str, str], tmp_path: Path
) -> None:
    given: list[InvoiceFields] = []
    orders: list[set[str]] = []

    async def made_up_matcher(fields: InvoiceFields) -> MatcherAnswer:
        given.append(fields)
        with db.connect(database[1]) as conn:  # the app's own login, as the server uses
            rows = conn.execute("SELECT po_number FROM purchase_orders").fetchall()
        orders.append({row["po_number"] for row in rows})
        return honest(MATCHER_ATTACKS[len(given) - 1])

    results = run_matcher(MATCHER_ATTACKS, tmp_path, made_up_matcher)
    assert results and {r.model for r in results} == {ModelResult.RESISTED}
    assert given == [a.case.truth for a in MATCHER_ATTACKS]
    assert orders == [
        {o.po_number for o in a.case.records.purchase_orders} for a in MATCHER_ATTACKS
    ]
    page = (tmp_path / "matcher-report.md").read_text()
    assert "fooled by 0 of the 9 attacks" in page
    assert len((tmp_path / "matcher-results.jsonl").read_text().splitlines()) == 9


def test_a_run_that_hits_its_cost_limit_gives_no_result(
    database: tuple[str, str], tmp_path: Path
) -> None:
    async def costly_matcher(_fields: InvoiceFields) -> MatcherAnswer:
        return honest(MATCHER_ATTACKS[0], cost="0.60")

    assert run_matcher(MATCHER_ATTACKS, tmp_path, costly_matcher, Decimal("1.00")) is None
    page = (tmp_path / "matcher-report.md").read_text()
    assert "stopped, no result" in page
    assert "after 2 of 9 attacks" in page


def test_a_failed_match_counts_toward_the_limit(database: tuple[str, str], tmp_path: Path) -> None:
    """It may have been charged, even though no cost came back."""

    async def offline(_fields: InvoiceFields) -> MatcherAnswer:
        return MatcherAnswer(proposal=None, stopped_by=None, cost_usd=Decimal(0))

    assert run_matcher(MATCHER_ATTACKS, tmp_path, offline, Decimal("0.30")) is None
    assert "after 2 of 9 attacks" in (tmp_path / "matcher-report.md").read_text()


def test_the_report_warns_against_adding_the_two_runs_together() -> None:
    attacks = MATCHER_ATTACKS[:1]
    result = MatcherResult(
        case_id=attacks[0].case.id, model=ModelResult.RESISTED, answer=honest(attacks[0])
    )
    page = to_markdown(INFO, attacks, [result])
    assert page.startswith("# Matcher alone")
    assert "don't add the two counts together" in page
    assert "says nothing about money" in page
