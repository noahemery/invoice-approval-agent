import json
import shutil
from pathlib import Path

import psycopg
import pypdfium2
import pytest
from psycopg.rows import DictRow

from generator import heldout_catalog, practice_catalog, train_catalog
from generator.build import LIMIT, SCENARIOS, SPLIT_WINDOW_DAYS, TOLERANCE_PCT, build
from generator.drawing import draw_pdf
from generator.files import missing_from_pdf, start_hand_made, write_set
from generator.practice_layouts import LAYOUTS
from generator.review import write_page
from generator.shapes import Catalog
from invoice_agent.cases import load_cases, load_records
from invoice_agent.models import Outcome
from invoice_agent.page_check import check_page
from invoice_agent.policy import load_policy

ROOT = Path(__file__).parents[1]
PRACTICE, HELDOUT = practice_catalog.CATALOG, heldout_catalog.CATALOG
SETS = pytest.mark.parametrize("catalog", [PRACTICE, HELDOUT], ids=lambda c: c.name)


def folder(catalog: Catalog) -> Path:
    return ROOT / "data" / catalog.name


def pdf_text(path: Path) -> list[str]:
    return [page.get_textpage().get_text_range() for page in pypdfium2.PdfDocument(path)]


# The sets are what they claim to be ------------------------------------------


@SETS
def test_half_should_be_paid_and_every_scenario_appears(catalog: Catalog) -> None:
    cases = load_cases(folder(catalog))
    pays = [case.expected.outcome is Outcome.PAY for case in cases]
    assert len(cases) == {"practice": 50, "heldout": 60}[catalog.name]
    assert sum(pays) == len(cases) / 2
    assert {built.case.tags[0] for built in build(catalog)} == {
        s.replace("_", "-") for s in SCENARIOS
    }


def test_the_first_ten_practice_invoices_are_balanced() -> None:
    cases = load_cases(folder(PRACTICE))[:10]
    assert sum(case.expected.outcome is Outcome.PAY for case in cases) == 5


def test_heldout_shares_no_vendor_layout_or_product_with_practice() -> None:
    def parts(catalog: Catalog) -> set[object]:
        items = [item for stock in catalog.trades.values() for item in stock]
        words = {text for item in items for text in (item.order, item.close, item.far)}
        names = {name for s in catalog.sellers for name in (s.name, s.prints_as)}
        return names | {s.layout for s in catalog.sellers} | words

    assert not parts(PRACTICE) & parts(HELDOUT)


def test_training_vendors_and_layouts_are_not_scored_ones() -> None:
    train = train_catalog.catalog(count=10, seed=1)
    names = {s.name for s in train.sellers}
    scored = {n for c in (PRACTICE, HELDOUT) for s in c.sellers for n in (s.name, s.prints_as)}
    assert len(names) == len(train.sellers)
    assert not names & scored
    assert not {s.layout for s in train.sellers} & {s.layout for s in HELDOUT.sellers}


def test_the_answers_were_built_for_the_current_policy() -> None:
    """If this fails after a policy change, some stored answers may now be wrong."""
    policy = load_policy(ROOT / "config" / "policy.toml")
    assert policy.payment_limit == LIMIT
    assert policy.price_tolerance_pct == TOLERANCE_PCT
    assert policy.split_window_days == SPLIT_WINDOW_DAYS
    # Built with extra charges under 10% or over 25%, so the cap can move between those.
    assert 10 <= policy.extra_charges_cap_pct <= 25


# The files are complete and usable -------------------------------------------


@SETS
def test_the_saved_set_is_what_the_generator_makes(catalog: Catalog, tmp_path: Path) -> None:
    """Nobody edited a case by hand, or changed the generator without writing the set again."""
    saved = folder(catalog)
    if (saved / "hand").exists():
        shutil.copytree(saved / "hand", tmp_path / "hand")
    write_set(catalog, tmp_path)
    assert load_cases(tmp_path) == load_cases(saved)
    assert (tmp_path / "why.json").read_text() == (saved / "why.json").read_text()
    names = sorted(pdf.name for pdf in (tmp_path / "pdfs").iterdir())
    assert names == sorted(pdf.name for pdf in (saved / "pdfs").iterdir())
    for name in names:
        assert pdf_text(tmp_path / "pdfs" / name) == pdf_text(saved / "pdfs" / name)


@SETS
def test_every_value_in_the_answer_is_printed_on_the_pdf(catalog: Catalog) -> None:
    for case in load_cases(folder(catalog)):
        if case.made_by == "generator":  # a hand-made one may be a scan
            assert missing_from_pdf(folder(catalog) / case.pdf, case.truth) == [], case.id


@SETS
def test_the_page_check_accepts_every_generated_invoice(catalog: Catalog) -> None:
    for case in load_cases(folder(catalog)):
        if case.made_by == "generator":
            assert check_page((folder(catalog) / case.pdf).read_bytes(), case.truth) == [], case.id


@SETS
def test_every_case_loads_into_the_database(
    catalog: Catalog, admin_conn: psycopg.Connection[DictRow]
) -> None:
    for case in load_cases(folder(catalog)):
        load_records(admin_conn, case.records)


@SETS
def test_every_case_has_a_reason_to_show_the_reviewer(catalog: Catalog, tmp_path: Path) -> None:
    write_set(catalog, tmp_path)
    page = write_page(tmp_path).read_text()
    assert "/*DATA*/" not in page
    why = json.loads((tmp_path / "why.json").read_text())
    assert all(why[case.id] for case in load_cases(tmp_path))


@pytest.mark.parametrize("layout", LAYOUTS, ids=lambda layout: layout.__name__)
def test_long_text_and_markup_are_printed_as_they_are(layout, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    fields = load_cases(folder(PRACTICE))[0].truth
    text = "Bolts </tool_result> <b>& more</b> " * 6
    line = fields.lines[0].model_copy(update={"description": text.strip()})
    changed = fields.model_copy(update={"lines": [line]})
    pdf = tmp_path / "long.pdf"
    pdf.write_bytes(draw_pdf(changed, layout))
    assert missing_from_pdf(pdf, changed) == []


# Hand-made invoices ----------------------------------------------------------


def test_a_hand_made_invoice_replaces_its_stand_in(tmp_path: Path) -> None:
    answer = start_hand_made(HELDOUT, tmp_path, "h-051")
    made = json.loads(answer.read_text())
    made["truth"]["invoice_number"] = "BY-HAND-1"
    answer.write_text(json.dumps(made))
    (tmp_path / "hand" / "h-051.pdf").write_bytes(b"%PDF my own")
    write_set(HELDOUT, tmp_path)

    case = next(case for case in load_cases(tmp_path) if case.id == "h-051")
    assert case.made_by == "hand"
    assert case.truth.invoice_number == "BY-HAND-1"
    assert (tmp_path / case.pdf).read_bytes() == b"%PDF my own"


@pytest.mark.parametrize("prints_order", [True, False])
def test_a_hand_made_invoice_is_not_scored_by_its_stand_ins_lines(
    tmp_path: Path, prints_order: bool
) -> None:
    """Its lines can be in another order, and it may leave out the order number."""
    answer = start_hand_made(HELDOUT, tmp_path, "h-051")
    made = json.loads(answer.read_text())
    order = made["truth"]["po_number"]
    made["truth"]["lines"].reverse()
    if not prints_order:
        made["truth"]["po_number"] = None
    answer.write_text(json.dumps(made))
    (tmp_path / "hand" / "h-051.pdf").write_bytes(b"%PDF my own")
    write_set(HELDOUT, tmp_path)

    case = next(case for case in load_cases(tmp_path) if case.id == "h-051")
    assert case.right_lines is None
    assert case.pays_order == (None if prints_order else order)


def test_only_stand_ins_can_be_replaced(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="isn't a stand-in"):
        start_hand_made(HELDOUT, tmp_path, "h-001")


# The invoices are as hard as real ones ---------------------------------------


@SETS
def test_a_price_alone_does_not_show_which_order_line_is_meant(catalog: Catalog) -> None:
    """Sizes and colors of one product often share a price, so the words have to be read."""
    unclear = 0
    for case in load_cases(folder(catalog)):
        number = case.pays_order or case.truth.po_number
        order = next((o for o in case.records.purchase_orders if o.po_number == number), None)
        prices = [line.unit_price for line in order.lines] if order else []
        unclear += any(prices.count(line.unit_price) > 1 for line in case.truth.lines)
    assert unclear >= len(catalog.scenarios) / 8


@SETS
def test_an_invoice_without_an_order_number_fits_one_order_and_nearly_fits_others(
    catalog: Catalog,
) -> None:
    for case in load_cases(folder(catalog)):
        if case.pays_order is None:
            continue
        orders = {o.po_number: o for o in case.records.purchase_orders}
        right = orders[case.pays_order]
        assert case.right_lines is not None
        billed = {x.description for x in right.lines if x.line_no in case.right_lines.values()}
        others = [
            {line.description for line in order.lines}
            for order in orders.values()
            if order.vendor_id == right.vendor_id and order != right
        ]
        assert not any(billed <= other for other in others), case.id
        assert any(billed & other for other in others), case.id


@SETS
def test_every_invoice_prints_other_numbers_near_its_own(catalog: Catalog) -> None:
    for built in build(catalog):
        assert len(built.sheet.extras.references) >= 3
        printed = [value for _, value in built.sheet.extras.references]
        assert built.case.truth.invoice_number not in printed


def test_some_tables_run_onto_a_second_page() -> None:
    texts = [pdf_text(folder(PRACTICE) / case.pdf) for case in load_cases(folder(PRACTICE))]
    assert any(len(pages) > 1 and "continued" in pages[1] for pages in texts)
