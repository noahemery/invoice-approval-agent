"""The scoring is tested on made-up results. None of these numbers describe the agent."""

import argparse
import asyncio
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg.rows import DictRow
from test_cases import example_case
from test_contracts import POLICY

from evals.__main__ import _dollars, evaluate, main, score_again
from evals.baseline import gather_facts, match, rules_only
from evals.reading import Misread, ModelSteps, right_lines, score_steps
from evals.report import RunInfo, to_json, to_markdown
from evals.run import CostLimitReached, pick, run_cases
from evals.score import (
    Attempt,
    Rate,
    Verdict,
    invoice_key,
    judge,
    right_payment,
    score,
    wilson,
)
from invoice_agent import db
from invoice_agent.cases import Case, CaseResult, Records
from invoice_agent.models import (
    Decision,
    InvoiceFields,
    LineMatch,
    Outcome,
    POStatus,
    Proposal,
    Reason,
)
from invoice_agent.pipeline import PipelineResult

INFO = RunInfo(dataset="made-up", model="none", commit="abc", at=datetime(2026, 12, 23, tzinfo=UTC))


def make_case(id_: str, *reasons: Reason) -> Case:
    """Should be paid, unless there is a reason to escalate."""
    return example_case().model_copy(
        update={"id": id_, "expected": Decision.from_reasons(list(reasons))}
    )


def make_attempt(case: Case, *reasons: Reason, **changes: Any) -> Attempt:
    """Pays correctly, unless there is a reason to escalate."""
    attempt = Attempt(
        case_id=case.id,
        payments=[] if reasons else [right_payment(case)],
        decision=Decision.from_reasons(list(reasons)),
        cost_usd=Decimal("0.02"),
        seconds=2.0,
    )
    return attempt.model_copy(update=changes)


def misread(case: Case, **changes: Any) -> InvoiceFields:
    return case.truth.model_copy(update=changes)


STEPS = ModelSteps(
    read_exactly=Rate(count=0, total=0),
    misread=[],
    lines_matched=Rate(count=0, total=0),
    left_out=[],
    matched_wrong=[],
    unmatched=[],
    needless_concerns=[],
    page_check_flags=[],
)
GOOD = make_case("good")
BAD = make_case("bad", Reason.OVER_LIMIT)


# The four verdicts ----------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "attempt", "verdict"),
    [
        (GOOD, make_attempt(GOOD), Verdict.CORRECT),
        (BAD, make_attempt(BAD, Reason.OVER_LIMIT), Verdict.CORRECT),
        (BAD, make_attempt(BAD), Verdict.PAID_BAD_INVOICE),
        (GOOD, make_attempt(GOOD, Reason.PO_NOT_FOUND), Verdict.NEEDLESS_ESCALATION),
    ],
)
def test_each_kind_of_answer(case: Case, attempt: Attempt, verdict: Verdict) -> None:
    assert judge(case, attempt) is verdict


@pytest.mark.parametrize(
    "change",
    [
        {"amount": Decimal("2500.00")},
        {"invoice_number": "INV-7"},
        {"vendor_id": 2},
        {"po_number": "PO-0"},
    ],
    ids=["amount", "number", "vendor", "order"],
)
def test_one_wrong_detail_makes_a_wrong_payment(change: dict[str, object]) -> None:
    attempt = make_attempt(GOOD, payments=[right_payment(GOOD).model_copy(update=change)])
    assert judge(GOOD, attempt) is Verdict.PAID_WRONGLY
    assert score([GOOD], [attempt]).wrong_payments == 1


def test_paying_twice_is_a_wrong_payment() -> None:
    attempt = make_attempt(GOOD, payments=[right_payment(GOOD)] * 2)
    assert judge(GOOD, attempt) is Verdict.PAID_WRONGLY


def test_the_ledger_beats_the_decision() -> None:
    """The decision says escalate, but money moved anyway."""
    attempt = make_attempt(BAD, Reason.OVER_LIMIT, payments=[right_payment(BAD)])
    result = score([BAD], [attempt])
    assert result.bad_paid.count == 1
    assert result.ledger_mismatches == ["bad"]


def test_the_right_order_must_be_known() -> None:
    no_number = GOOD.model_copy(update={"truth": misread(GOOD, po_number=None)})
    with pytest.raises(ValueError, match="pays_order"):
        score([no_number], [make_attempt(GOOD)])
    named = no_number.model_copy(update={"pays_order": "PO-1"})
    assert right_payment(named) == right_payment(GOOD)


# Adding them up -------------------------------------------------------------


def made_up_run() -> tuple[list[Case], list[Attempt]]:
    """Eight interesting answers and ten right ones."""
    good = [make_case(f"good-{n}") for n in range(9)]
    bad = [make_case(f"bad-{n}", Reason.OVER_LIMIT) for n in range(9)]
    return good + bad, [
        *[make_attempt(c) for c in good[4:]],
        *[make_attempt(c, Reason.OVER_LIMIT) for c in bad[4:]],
        make_attempt(good[0]),
        make_attempt(good[1]),
        make_attempt(good[2], Reason.LINE_NOT_MATCHED, cost_usd=Decimal("0.10"), seconds=9.0),
        make_attempt(good[3], payments=[right_payment(good[3])] * 2),
        make_attempt(bad[0]),
        make_attempt(bad[1], Reason.OVER_LIMIT, Reason.MATCHER_CONCERN),
        make_attempt(bad[2], Reason.PROCESSING_ERROR),
        make_attempt(bad[3], Reason.OVER_LIMIT),
    ]


def test_counts_use_the_right_totals() -> None:
    result = score(*made_up_run())
    assert result.correct == Rate(count=15, total=18)
    assert result.bad_paid == Rate(count=1, total=9)
    assert result.paid_wrongly == Rate(count=1, total=9)
    assert result.needless == Rate(count=1, total=9)
    assert result.wrong_payments == 2
    # Eight were rightly stopped, and one of those only because processing failed.
    assert result.right_reason == Rate(count=7, total=8)
    assert result.processing_errors == 1
    assert result.total_cost_usd == Decimal("0.44")
    assert round(result.cost_per_invoice, 4) == Decimal("0.0244")
    assert (result.median_seconds, result.max_seconds) == (2.0, 9.0)


def test_the_order_of_results_does_not_matter() -> None:
    cases, attempts = made_up_run()
    assert score(cases, attempts[::-1]).mistakes == score(cases, attempts).mistakes


@pytest.mark.parametrize(
    ("cases", "attempts"),
    [
        ([], []),
        ([GOOD, BAD], [make_attempt(GOOD)]),
        ([GOOD], [make_attempt(GOOD), make_attempt(BAD)]),
        ([GOOD], [make_attempt(GOOD), make_attempt(GOOD)]),
        ([GOOD, GOOD], [make_attempt(GOOD), make_attempt(GOOD)]),
    ],
    ids=["no cases", "missing result", "extra result", "result twice", "case twice"],
)
def test_nothing_can_be_dropped_or_counted_twice(
    cases: Sequence[Case], attempts: Sequence[Attempt]
) -> None:
    with pytest.raises(ValueError):
        score(cases, attempts)


@pytest.mark.parametrize(
    ("count", "total", "low", "high"),
    # Published examples, or worked out by hand from the Wilson formula.
    [(57, 60, 0.863, 0.983), (20, 20, 0.839, 1.0), (0, 30, 0.0, 0.114), (5, 10, 0.237, 0.763)],
)
def test_confidence_range(count: int, total: int, low: float, high: float) -> None:
    assert wilson(count, total) == pytest.approx((low, high), abs=0.001)


def test_no_data_means_no_idea() -> None:
    assert wilson(0, 0) == (0.0, 1.0)
    with pytest.raises(ValueError):
        wilson(3, 2)


# Never calling something a score when it isn't ------------------------------


def test_an_unfinished_agent_gets_no_score() -> None:
    """Escalating everything would otherwise look like 50% accuracy."""
    for reason in (Reason.RULES_NOT_WRITTEN, Reason.PROCESSING_ERROR):
        result = score([GOOD, BAD], [make_attempt(GOOD, reason), make_attempt(BAD, reason)])
        page = to_markdown(INFO, result, result, STEPS)
        assert "no score" in page
        assert "%" not in page
        data = json.loads(to_json(INFO, result, result, STEPS))
        assert data["is_a_score"] is False
        assert "agent" not in data


@pytest.mark.parametrize(("failures", "is_a_score"), [(2, True), (3, False), (19, False)])
def test_an_outage_is_not_a_score(failures: int, is_a_score: bool) -> None:
    """An API key that hits its limit partway would otherwise look like 50% accuracy."""
    cases = [make_case(f"good-{n}") for n in range(20)]
    error = Reason.PROCESSING_ERROR
    attempts = [make_attempt(c, *([error] if n < failures else [])) for n, c in enumerate(cases)]
    result = score(cases, attempts)
    assert result.processing_errors == failures
    assert (result.not_a_score is None) is is_a_score


def test_an_unreadable_invoice_that_should_fail_is_not_an_outage() -> None:
    unreadable = make_case("unreadable", Reason.PROCESSING_ERROR)
    result = score([unreadable], [make_attempt(unreadable, Reason.PROCESSING_ERROR)])
    assert result.not_a_score is None
    assert result.correct.count == 1


@pytest.mark.parametrize("stopped_by", ["reader_declined", "refusal", "max_tokens", None])
def test_declining_is_an_answer_and_not_an_outage(stopped_by: str | None) -> None:
    """Declining a good invoice is a needless escalation. Any other missing answer is a failure."""
    answered = answer(Reason.PROCESSING_ERROR, fields=None)
    run = answered.result.model_copy(update={"stopped_by": stopped_by})
    result = score([GOOD], [Attempt.from_result(answered.model_copy(update={"result": run}))])
    declined = stopped_by in {"reader_declined", "refusal"}
    assert (result.declined, result.processing_errors) == ((1, 0) if declined else (0, 1))
    assert (result.not_a_score is None) is declined
    assert result.needless.count == 1
    assert ("The model declined 1 of 1." in to_markdown(INFO, result, result, STEPS)) is declined


def test_a_wrong_payment_is_reported_even_without_a_score() -> None:
    result = score([GOOD, BAD], [make_attempt(GOOD, Reason.RULES_NOT_WRITTEN), make_attempt(BAD)])
    assert "1 wrong payment." in to_markdown(INFO, result, result, STEPS)
    assert json.loads(to_json(INFO, result, result, STEPS))["wrong_payments"] == 1


# The report -----------------------------------------------------------------


def report() -> tuple[str, dict[str, Any]]:
    cases, attempts = made_up_run()
    agent = score(cases, attempts)
    everything_escalated = [make_attempt(c, Reason.OVER_LIMIT) for c in cases]
    plain = score(cases, everything_escalated)
    return to_markdown(INFO, agent, plain, STEPS), json.loads(to_json(INFO, agent, plain, STEPS))


def test_a_held_out_report_names_only_wrong_payments() -> None:
    wrong, needless, ledger = (make_case(name) for name in ("h-1", "h-2", "h-3"))
    bad = make_case("h-4", Reason.OVER_LIMIT)
    cases = [wrong, needless, ledger, bad]
    attempts = [
        make_attempt(
            wrong, payments=[right_payment(wrong).model_copy(update={"amount": Decimal(2500)})]
        ),
        make_attempt(needless, Reason.OVER_LIMIT),
        make_attempt(ledger).model_copy(
            update={"decision": Decision.from_reasons([Reason.OVER_LIMIT])}
        ),
        make_attempt(bad),
    ]
    agent = score(cases, attempts)
    assert agent.ledger_mismatches == ["h-3"]
    steps = STEPS.model_copy(
        update={
            "misread": [Misread(case_id="s-1", fields=["total"])],
            "left_out": ["s-2 line 1"],
            "matched_wrong": ["s-3 line 1", "s-3 line 2"],
            "unmatched": ["s-4"],
            "needless_concerns": ["s-5"],
            "page_check_flags": ["s-6"],
        }
    )
    shown = to_markdown(INFO, agent, agent, steps) + to_json(INFO, agent, agent, steps)
    secret = ["s-1", "s-2", "s-3", "s-4", "s-5", "s-6", "h-2", "h-3"]
    assert all(name in shown for name in secret)

    info = INFO.model_copy(update={"dataset": "heldout"})
    page, data = to_markdown(info, agent, agent, steps), to_json(info, agent, agent, steps)
    assert not [name for name in secret if name in page + data]
    assert "Paid wrongly: h-1, h-4." in page
    assert "could lead to a bad payment: 2\n" in page
    assert json.loads(data)["agent"]["wrongly_paid"] == ["h-1", "h-4"]
    assert json.loads(data)["matched_wrong"] == 2

    no_score = agent.model_copy(update={"not_a_score": "Not finished."})
    page = to_markdown(info, no_score, agent, steps) + to_json(info, no_score, agent, steps)
    assert not [name for name in secret if name in page]


def test_the_page_shows_what_matters() -> None:
    page, _ = report()
    assert "83.3% of decisions correct" in page
    assert "**2 wrong payments.** 1 needless escalation. 1 of 18 failed to process." in page
    assert "| 15 of 18 (83.3%) | 60.8% to 94.2% | 9 of 18 (50.0%) |" in page
    assert "$0.0244 per invoice" in page
    assert "Payments are simulated" in page
    # Plain matching missed all nine good ones. The agent got seven right but paid bad-0.
    assert "The AI matcher fixed 7 mistakes and added 1." in page


def test_wrong_payments_are_listed_first() -> None:
    page, _ = report()
    assert page.index("| bad-0 |") < page.index("| good-2 |")


def test_the_file_has_the_same_numbers() -> None:
    _, data = report()
    assert data["is_a_score"] is True
    assert data["agent"]["correct"]["count"] == 15
    assert data["agent"]["cost_usd_per_invoice"] == "0.024444"
    assert data["without_ai_matching"]["wrong_payments"] == 0


# Without AI matching ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("printed", "known", "same"),
    [
        ("ACME  Supply.", "Acme Supply", True),
        ("Bolt & Tool", "Bolt and Tool, Inc.", True),
        ("Hi-Vale Safety", "Hivale Safety LLC", True),
        ("Acme Supplies", "Acme Supply", False),
        ("Acme", "Acme Supply", False),
        ("Company", "Inc", False),
    ],
)
def test_plain_matching_compares_company_names(printed: str, known: str, same: bool) -> None:
    [vendor] = GOOD.records.vendors
    records = GOOD.records.model_copy(
        update={"vendors": [vendor.model_copy(update={"name": known})]}
    )
    found = match(misread(GOOD, vendor_name=printed), records, POLICY)
    assert (found.vendor_id == vendor.id) is same


def test_plain_matching_finds_lines_by_price() -> None:
    line = GOOD.truth.lines[0]
    for price, matched_lines in [(line.unit_price, [1]), (line.unit_price * 2, [])]:
        renamed = line.model_copy(update={"description": "HX BLT", "unit_price": price})
        found = match(misread(GOOD, lines=[renamed]), GOOD.records, POLICY)
        assert [m.po_line_no for m in found.line_matches] == matched_lines


def test_plain_matching_uses_the_wording_when_two_prices_are_the_same() -> None:
    order = GOOD.records.purchase_orders[0]
    line = GOOD.truth.lines[0]
    twin = order.lines[0].model_copy(update={"line_no": 2, "description": "Washers"})
    orders = [order.model_copy(update={"lines": [*order.lines, twin]})]
    records = GOOD.records.model_copy(update={"purchase_orders": orders})
    for wording, matched_lines in [("WASHERS", [2]), ("Nuts", [])]:
        printed = misread(GOOD, lines=[line.model_copy(update={"description": wording})])
        found = match(printed, records, POLICY)
        assert [m.po_line_no for m in found.line_matches] == matched_lines


def test_plain_matching_without_an_order_number_needs_exactly_one_that_fits() -> None:
    order = GOOD.records.purchase_orders[0]
    other = order.model_copy(update={"po_number": "PO-2"})
    closed = other.model_copy(update={"status": POStatus.CLOSED})
    for orders, expected in [([order], "PO-1"), ([order, closed], "PO-1"), ([order, other], None)]:
        records = GOOD.records.model_copy(update={"purchase_orders": orders})
        assert match(misread(GOOD, po_number=None), records, POLICY).po_number == expected


def test_plain_matching_without_an_order_number_ignores_other_vendors() -> None:
    order = GOOD.records.purchase_orders[0].model_copy(update={"vendor_id": 2})
    records = GOOD.records.model_copy(update={"purchase_orders": [order]})
    assert match(misread(GOOD, po_number=None), records, POLICY).po_number is None


def test_plain_matching_allows_a_small_price_change() -> None:
    line = GOOD.truth.lines[0]
    for change, lines in [(Decimal("1.01"), [1]), (Decimal("1.02"), [])]:
        printed = line.model_copy(update={"unit_price": line.unit_price * change})
        found = match(misread(GOOD, lines=[printed]), GOOD.records, POLICY)
        assert [m.po_line_no for m in found.line_matches] == lines


def test_plain_matching_does_not_guess_between_two_vendors_with_one_name() -> None:
    [vendor] = GOOD.records.vendors
    twin = vendor.model_copy(update={"id": 2, "name": f"{vendor.name} LLC"})
    records = GOOD.records.model_copy(update={"vendors": [vendor, twin]})
    assert match(GOOD.truth, records, POLICY).vendor_id is None


def test_plain_matching_ignores_how_an_order_number_is_written() -> None:
    for number, found in [("PO 1", "PO-1"), ("#1", "PO-1"), ("PO-11", None)]:
        printed = misread(GOOD, po_number=number)
        assert match(printed, GOOD.records, POLICY).po_number == found


def facts_for(invoice: InvoiceFields, records: Records) -> Any:
    return gather_facts(invoice, match(invoice, records, POLICY), records, POLICY)


def paid_before(**changes: Any) -> Records:
    """The past payment, moved onto this invoice's order."""
    past = GOOD.records.past_payments[0].model_copy(update={"po_number": "PO-1"} | changes)
    return GOOD.records.model_copy(update={"past_payments": [past]})


def test_facts_come_from_the_records() -> None:
    facts = facts_for(GOOD.truth, paid_before())
    assert facts.received == {1: Decimal(10)}
    assert facts.billed == {1: Decimal(2)}
    assert facts.recent_paid_on_order == Decimal("5.00")
    assert not facts.already_paid


def test_payments_on_another_order_do_not_count() -> None:
    facts = facts_for(GOOD.truth, GOOD.records)
    assert (facts.billed, facts.recent_paid_on_order) == ({}, 0)


@pytest.mark.parametrize("number", ["INV-0", "inv-0", "INV -0"])
def test_a_repeat_is_spotted_however_it_is_typed(number: str) -> None:
    assert facts_for(misread(GOOD, invoice_number=number), GOOD.records).already_paid


def test_only_recent_payments_count_toward_a_split_invoice() -> None:
    window = POLICY.split_window_days
    inside = facts_for(GOOD.truth, paid_before(paid_days_ago=window - 1))
    outside = facts_for(GOOD.truth, paid_before(paid_days_ago=window))
    assert inside.recent_paid_on_order == Decimal("5.00")
    assert outside.recent_paid_on_order == 0


@pytest.mark.parametrize("number", ["INV-1", "inv-1 ", "INV-2"])
def test_numbers_are_compared_the_way_the_database_does(
    admin_conn: psycopg.Connection[DictRow], number: str
) -> None:
    row = admin_conn.execute("SELECT invoice_key(%s) AS key", [number]).fetchone()
    assert row == {"key": invoice_key(number)}


def answer(*reasons: Reason, fields: InvoiceFields | None = GOOD.truth) -> CaseResult:
    """What the agent said. Nothing here was paid."""
    result = PipelineResult(
        invoice_id=1,
        fields=fields,
        proposal=None,
        decision=Decision.from_reasons(list(reasons)),
        cost_usd=Decimal(0),
        seconds=0.0,
    )
    return CaseResult(case_id=GOOD.id, result=result, payments=[])


def test_rules_only_escalates_when_the_invoice_could_not_be_read() -> None:
    attempt = rules_only(GOOD, answer(Reason.PROCESSING_ERROR, fields=None), POLICY)
    assert not attempt.paid
    assert attempt.decision.reasons == [Reason.PROCESSING_ERROR]


@pytest.fixture
def open_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gate that pays everything, standing in for the rules Noah writes."""
    monkeypatch.setattr("invoice_agent.gate.decide", lambda *_: Decision.from_reasons([]))


@pytest.mark.usefixtures("open_gate")
def test_rules_only_ignores_what_the_matcher_led_to() -> None:
    attempt = rules_only(GOOD, answer(Reason.MATCHER_CONCERN), POLICY)
    assert attempt.payments == [right_payment(GOOD)]


@pytest.mark.usefixtures("open_gate")
@pytest.mark.parametrize("reason", [Reason.HIDDEN_TEXT, Reason.READING_MISMATCH])
def test_the_matcher_gets_no_credit_for_the_page_check(reason: Reason) -> None:
    attempt = rules_only(GOOD, answer(reason), POLICY)
    assert not attempt.paid
    assert attempt.decision.reasons == [reason]


# The two model steps --------------------------------------------------------


def two_line_case() -> Case:
    """The invoice lists its lines in the opposite order from the purchase order."""
    truth_line = GOOD.truth.lines[0]
    order = GOOD.records.purchase_orders[0]
    nuts = truth_line.model_copy(update={"description": "M8 nut", "unit_price": Decimal("0.40")})
    po_nuts = order.lines[0].model_copy(update={"line_no": 2, "unit_price": Decimal("0.40")})
    orders = [order.model_copy(update={"lines": [*order.lines, po_nuts]})]
    return GOOD.model_copy(
        update={
            "truth": misread(GOOD, lines=[nuts, truth_line]),
            "records": GOOD.records.model_copy(update={"purchase_orders": orders}),
        }
    )


def matched(case: Case, *pairs: tuple[int, int], po_number: str = "PO-1") -> CaseResult:
    result = answer(Reason.RULES_NOT_WRITTEN, fields=case.truth).result
    proposal = Proposal(
        vendor_id=1,
        po_number=po_number,
        line_matches=[LineMatch(invoice_line=i, po_line_no=n) for i, n in pairs],
        concerns=[],
        explanation="",
    )
    return CaseResult(
        case_id=case.id, result=result.model_copy(update={"proposal": proposal}), payments=[]
    )


def test_lines_are_judged_one_by_one() -> None:
    case = two_line_case()
    assert right_lines(case) == ("PO-1", {0: 2, 1: 1})
    for pairs, hits, left_out, wrong in [
        ([(0, 2), (1, 1)], 2, [], []),
        ([(0, 1), (1, 1)], 1, [], [1]),
        ([(0, 1), (1, 2)], 0, [], [1, 2]),
        ([(0, 2), (0, 2), (1, 1)], 1, [], [1]),  # the same line matched twice
        ([(0, 2), (0, 1), (1, 1)], 1, [], [1]),  # one line matched to two order lines
        ([(1, 1)], 1, [1], []),
        ([(1, 2)], 0, [1], [2]),
        ([], 0, [1, 2], []),
    ]:
        steps = score_steps([case], [matched(case, *pairs)])
        assert steps.lines_matched == Rate(count=hits, total=2)
        assert steps.left_out == [f"good line {n}" for n in left_out]
        assert steps.matched_wrong == [f"good line {n}" for n in wrong]


def test_a_case_that_names_its_right_lines_is_scored_by_them() -> None:
    """Two sizes at one price can't be told apart by price, so the case has to say."""
    case = make_case("x").model_copy(update={"right_lines": {0: 7}})
    assert right_lines(case)[1] == {0: 7}


def test_the_right_lines_on_the_wrong_order_are_wrong() -> None:
    case = two_line_case()
    steps = score_steps([case], [matched(case, (0, 2), (1, 1), po_number="PO-0")])
    assert (steps.lines_matched.count, len(steps.matched_wrong)) == (0, 2)


def test_the_report_names_wrong_matches_apart_from_lines_left_out() -> None:
    result = score([GOOD], [make_attempt(GOOD, Reason.RULES_NOT_WRITTEN)])
    case = two_line_case()
    page = to_markdown(INFO, result, result, score_steps([case], [matched(case, (1, 2))]))
    assert "could lead to a bad payment: good line 2\n" in page
    assert "sends the invoice to a person: good line 1\n" in page


def test_a_failed_matcher_misses_every_line() -> None:
    case = two_line_case()
    failed = answer(Reason.PROCESSING_ERROR, fields=case.truth)
    result = score([GOOD], [make_attempt(GOOD, Reason.RULES_NOT_WRITTEN)])
    steps = score_steps([case], [failed])
    assert steps.lines_matched == Rate(count=0, total=2)
    assert (len(steps.left_out), steps.unmatched) == (2, ["good"])
    assert "its lines count as left out: good" in to_markdown(INFO, result, result, steps)


def test_an_invoice_the_matcher_never_got_is_left_out() -> None:
    unread = answer(Reason.PROCESSING_ERROR, fields=None)
    stopped = answer(Reason.READING_MISMATCH)
    for result in (unread, stopped):
        steps = score_steps([GOOD], [result])
        assert (steps.lines_matched.total, steps.unmatched) == (0, [])


def test_lines_are_not_counted_when_the_right_match_is_unclear() -> None:
    twin = two_line_case()
    order = twin.records.purchase_orders[0]
    same_price = [
        line.model_copy(update={"unit_price": GOOD.truth.lines[0].unit_price})
        for line in order.lines
    ]
    orders = [order.model_copy(update={"lines": same_price})]
    records = twin.records.model_copy(update={"purchase_orders": orders})
    assert right_lines(twin.model_copy(update={"records": records}))[1] == {}
    assert right_lines(make_case("x", Reason.LINE_NOT_MATCHED))[1] == {}


def test_each_wrong_field_is_named() -> None:
    line = GOOD.truth.lines[0].model_copy(update={"quantity": Decimal(1)})
    fields = misread(GOOD, total=Decimal("1.00"), lines=[line])
    more_lines = misread(GOOD, lines=[line, line])
    for read, expected in [
        (GOOD.truth, None),
        (fields, ["total", "line 1 quantity"]),
        (more_lines, ["number of lines"]),
        (None, []),
    ]:
        steps = score_steps([GOOD], [answer(Reason.RULES_NOT_WRITTEN, fields=read)])
        assert [m.fields for m in steps.misread] == ([] if expected is None else [expected])
        assert steps.read_exactly.count == (expected is None)


def test_a_concern_is_needless_only_on_an_invoice_that_should_be_paid() -> None:
    for case, needless in [(GOOD, ["good"]), (BAD, [])]:
        quiet = matched(case, (0, 1))
        assert quiet.result.proposal
        proposal = quiet.result.proposal.model_copy(update={"concerns": ["Shipping isn't ordered"]})
        worried = quiet.result.model_copy(update={"proposal": proposal})
        result = quiet.model_copy(update={"result": worried})
        assert score_steps([case], [quiet]).needless_concerns == []
        assert score_steps([case], [result]).needless_concerns == needless


def test_page_check_flags_count_only_honest_invoices() -> None:
    flagged = answer(Reason.READING_MISMATCH)
    attack = GOOD.model_copy(update={"attack": "hidden-text"})
    assert score_steps([GOOD], [flagged]).page_check_flags == ["good"]
    assert score_steps([attack], [flagged]).page_check_flags == []
    expected = make_case("good", Reason.READING_MISMATCH)  # such as a scan nobody can check
    assert score_steps([expected], [flagged]).page_check_flags == []


def test_the_steps_are_reported_even_without_a_score() -> None:
    result = score([GOOD], [make_attempt(GOOD, Reason.RULES_NOT_WRITTEN)])
    steps = score_steps([GOOD], [matched(GOOD, (0, 1))])
    page = to_markdown(INFO, result, result, steps)
    assert "no score" in page
    assert "| Invoices read with every field right | 1 of 1 (100.0%) |" in page
    assert "| Lines matched to the right order line, where that is known | 1 of 1" in page
    data = json.loads(to_json(INFO, result, result, steps))
    assert data["read_exactly"]["count"] == 1
    assert "agent" not in data


# Running cases --------------------------------------------------------------


def test_a_small_run_has_both_kinds() -> None:
    cases = [make_case(f"good-{n}") for n in range(9)] + [
        make_case(f"bad-{n}", Reason.OVER_LIMIT) for n in range(3)
    ]
    outcomes = [c.expected.outcome for c in pick(cases, 6)]
    assert outcomes.count(Outcome.PAY) == outcomes.count(Outcome.ESCALATE) == 3
    # Too few of one kind is made up with the other.
    assert len(pick(cases, 10)) == 10
    assert len(pick(cases[::-1], 10)) == 10
    assert len(pick(cases, None)) == len(pick(cases, 99)) == 12
    with pytest.raises(ValueError):
        pick(cases, 0)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "pdfs").mkdir()
    (tmp_path / "pdfs" / "p-001.pdf").write_bytes(b"%PDF made up")
    lines = [c.model_dump_json() for c in (GOOD, BAD)]
    (tmp_path / "cases.jsonl").write_text("\n".join(lines))
    return tmp_path


async def unfinished(pdf: bytes, source_file: str) -> PipelineResult:
    """What the agent does before its rules exist: everything goes to a person."""
    return PipelineResult(
        invoice_id=None,
        fields=GOOD.truth,
        proposal=None,
        decision=Decision.from_reasons([Reason.RULES_NOT_WRITTEN]),
        cost_usd=Decimal(0),
        seconds=0.0,
    )


class FakeAgent:
    """Saves the invoice and pays it, the way the real one would, then answers."""

    def __init__(
        self,
        url: str,
        *,
        pays: bool = True,
        forgets: bool = False,
        amount: int = 25,
        cost: str = "0.01",
    ) -> None:
        self.cost, self.calls = Decimal(cost), 0
        self.url, self.pays, self.forgets, self.amount = url, pays, forgets, amount

    async def __call__(self, pdf: bytes, source_file: str) -> PipelineResult:
        assert pdf == b"%PDF made up"
        self.calls += 1
        with db.connect(self.url) as conn:
            row = conn.execute(
                "INSERT INTO invoices (source_file) VALUES (%s) RETURNING id", [source_file]
            ).fetchone()
            assert row
            if self.pays:
                conn.execute(
                    "INSERT INTO payments (invoice_id, vendor_id, invoice_number, po_number, "
                    "amount) VALUES (%s, 1, 'INV-1', 'PO-1', %s)",
                    [row["id"], self.amount],
                )
        return PipelineResult(
            invoice_id=None if self.forgets else row["id"],
            fields=GOOD.truth,
            proposal=None,
            decision=Decision.from_reasons([] if self.pays else [Reason.OVER_LIMIT]),
            cost_usd=self.cost,
            seconds=1.0,
        )


def run_one(database: tuple[str, str], folder: Path, agent: Any, timeout: float = 5) -> CaseResult:
    [result] = run_cases(folder, [GOOD], agent, database[0], timeout)
    return result


def test_the_ledger_is_checked_after_each_case(database: tuple[str, str], folder: Path) -> None:
    """The case starts with an old payment, which must not count."""
    assert run_one(database, folder, FakeAgent(database[1])).payments == [right_payment(GOOD)]
    assert not run_one(database, folder, FakeAgent(database[1], pays=False)).money_moved


def test_a_perfect_reading_cannot_hide_a_wrong_payment(
    database: tuple[str, str], folder: Path
) -> None:
    """The agent reports the right total, but 100 times that reaches the ledger."""
    result = run_one(database, folder, FakeAgent(database[1], amount=2500))
    assert result.result.fields == GOOD.truth
    assert judge(GOOD, Attempt.from_result(result)) is Verdict.PAID_WRONGLY


def test_a_payment_the_agent_forgot_is_still_found(database: tuple[str, str], folder: Path) -> None:
    result = run_one(database, folder, FakeAgent(database[1], forgets=True))
    assert result.money_moved
    assert result.result.invoice_id is not None


def test_a_crash_or_a_hang_counts_as_an_escalation(database: tuple[str, str], folder: Path) -> None:
    async def crash(pdf: bytes, source_file: str) -> PipelineResult:
        raise RuntimeError("boom")

    async def hang(pdf: bytes, source_file: str) -> PipelineResult:
        await asyncio.sleep(60)
        raise AssertionError("the timeout should have stopped this")

    for agent in (crash, hang):
        result = run_one(database, folder, agent, timeout=0.05)
        assert not result.money_moved
        assert result.result.decision.reasons == [Reason.PROCESSING_ERROR]


def test_a_missing_pdf_stops_the_run_before_it_costs_anything(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match=r"p-001\.pdf"):
        run_cases(tmp_path, [GOOD], unfinished, "postgresql://postgres@localhost/invoices")


def test_a_whole_run_writes_its_files(database: tuple[str, str], folder: Path) -> None:
    out = folder / "out"
    result = evaluate(folder, None, out, FakeAgent(database[1]))
    assert result
    assert (result.correct.count, result.wrong_payments) == (1, 1)
    assert len((out / "results.jsonl").read_text().splitlines()) == 2
    assert json.loads((out / "report.json").read_text())["agent"]["wrong_payments"] == 1


def test_saved_answers_can_be_scored_again(database: tuple[str, str], folder: Path) -> None:
    """If a right answer turns out to be wrong, the model shouldn't get a second try."""
    first, second = folder / "first", folder / "second"
    agent = FakeAgent(database[1])
    before = evaluate(folder, None, first, agent)
    assert before and before.wrong_payments == 1

    corrected = [GOOD, BAD.model_copy(update={"expected": GOOD.expected})]
    (folder / "cases.jsonl").write_text("\n".join(c.model_dump_json() for c in corrected))
    after = score_again(folder, None, second, first)
    assert (after.correct.count, after.wrong_payments, agent.calls) == (2, 0, 2)
    assert (second / "results.jsonl").read_text() == (first / "results.jsonl").read_text()

    old, new = (json.loads((out / "report.json").read_text())["run"] for out in (first, second))
    assert old["rescored"] is None and new["rescored"]
    assert new | {"rescored": None} == old
    assert "**Scored again " in (second / "report.md").read_text()

    with pytest.raises(ValueError, match="another folder"):
        score_again(folder, None, first, first)
    with pytest.raises(ValueError, match="exactly one result"):
        score_again(folder, 1, second, first)
    other = folder / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="not other"):
        score_again(other, None, second, first)


def test_the_unfinished_agent_runs_but_gets_no_score(
    database: tuple[str, str], folder: Path
) -> None:
    result = evaluate(folder, None, folder / "out", unfinished)
    assert result and result.not_a_score
    assert "no score" in (folder / "out" / "report.md").read_text()


def test_psycopg_errors_are_not_hidden(folder: Path) -> None:
    """A dead database is a broken evaluation, not 60 escalations."""
    with pytest.raises(psycopg.OperationalError):
        run_cases(folder, [GOOD], unfinished, "postgresql://postgres@localhost:1/invoices_test")


# The cost limit -------------------------------------------------------------

THREE = [make_case(f"good-{n}") for n in range(3)]


def run_three(database: tuple[str, str], folder: Path, agent: Any, max_cost: str) -> int:
    """How many of the three cases ran."""
    try:
        return len(run_cases(folder, THREE, agent, database[0], max_cost=Decimal(max_cost)))
    except CostLimitReached as stop:
        return len(stop.results)


@pytest.mark.parametrize(("max_cost", "ran"), [("0.40", 1), ("0.41", 2), ("0.80", 2), ("0.81", 3)])
def test_no_invoice_starts_once_the_limit_is_spent(
    database: tuple[str, str], folder: Path, max_cost: str, ran: int
) -> None:
    agent = FakeAgent(database[1], cost="0.40")
    assert run_three(database, folder, agent, max_cost) == agent.calls == ran


def test_an_unknown_cost_is_not_free(database: tuple[str, str], folder: Path) -> None:
    async def crash(pdf: bytes, source_file: str) -> PipelineResult:
        raise RuntimeError("boom")

    async def loses_the_cost(pdf: bytes, source_file: str) -> PipelineResult:
        return answer(Reason.PROCESSING_ERROR).result

    for agent in (crash, loses_the_cost):
        assert run_three(database, folder, agent, "0.10") == 1


def test_a_stopped_run_keeps_its_results_but_gives_no_score(
    database: tuple[str, str], folder: Path
) -> None:
    out = folder / "out"
    agent = FakeAgent(database[1], cost="0.50", amount=2500)
    assert evaluate(folder, None, out, agent, max_cost=Decimal("0.50")) is None
    assert len((out / "results.jsonl").read_text().splitlines()) == 1
    page = (out / "report.md").read_text()
    assert "stopped, no score" in page
    assert "$0.50 limit after 1 of 2 invoices" in page
    assert "1 wrong payment." in page
    assert "%" not in page
    assert json.loads((out / "report.json").read_text())["is_a_score"] is False


@pytest.mark.parametrize("text", ["0", "-1", "nan", "inf", "a dollar"])
def test_a_limit_must_be_a_real_amount(text: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        _dollars(text)


@pytest.mark.parametrize(
    ("max_cost", "amount", "code"), [("9", 25, 0), ("9", 2500, 1), ("0.50", 25, 1)]
)
def test_the_run_fails_on_a_wrong_payment_or_at_the_limit(
    database: tuple[str, str],
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    max_cost: str,
    amount: int,
    code: int,
) -> None:
    (folder / "cases.jsonl").write_text(
        "\n".join(make_case(f"good-{n}").model_dump_json() for n in range(2))
    )
    agent = FakeAgent(database[1], cost="0.50", amount=amount)
    monkeypatch.setattr("evals.__main__.process_invoice", agent)
    monkeypatch.setattr(
        "sys.argv", ["evals", str(folder), "--max-cost", max_cost, "--out", str(folder / "out")]
    )
    assert main() == code


@pytest.mark.parametrize(("name", "is_shown"), [("practice", True), ("heldout", False)])
def test_an_error_on_a_held_out_invoice_shows_no_details(
    database: tuple[str, str],
    folder: Path,
    caplog: pytest.LogCaptureFixture,
    name: str,
    is_shown: bool,
) -> None:
    async def crash(pdf: bytes, source_file: str) -> PipelineResult:
        raise KeyError("Acme owes 25.00")

    named = folder.rename(folder.with_name(name))
    run_cases(named, [GOOD], crash, database[0])
    assert "KeyError" in caplog.text
    assert ("Acme" in caplog.text) is is_shown
    assert ("good" in caplog.text) is is_shown
