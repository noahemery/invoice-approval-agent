import json
import shutil
from collections import Counter
from datetime import date
from itertools import combinations
from pathlib import Path

import psycopg
import pypdfium2
import pytest
from psycopg.rows import DictRow

from generator import (
    dev2_catalog,
    dev_catalog,
    final_catalog,
    heldout_catalog,
    practice_catalog,
    train_catalog,
)
from generator.build import LIMIT, SCENARIOS, SPLIT_WINDOW_DAYS, TOLERANCE_PCT, build
from generator.drawing import day, draw_pdf
from generator.files import missing_from_pdf, start_hand_made, write_set
from generator.mixed_layouts import Mixed
from generator.practice_layouts import LAYOUTS
from generator.review import write_page
from generator.shapes import Catalog, Sheet, Style
from invoice_agent.cases import Case, load_cases, load_records
from invoice_agent.models import Outcome
from invoice_agent.page_check import check_page
from invoice_agent.policy import load_policy

ROOT = Path(__file__).parents[1]
PRACTICE, HELDOUT = practice_catalog.CATALOG, heldout_catalog.CATALOG
SCORED = [PRACTICE, HELDOUT, dev_catalog.CATALOG, dev2_catalog.CATALOG, final_catalog.CATALOG]
SETS = pytest.mark.parametrize("catalog", SCORED, ids=lambda c: c.name)


def folder(catalog: Catalog) -> Path:
    return ROOT / "data" / catalog.name


def pdf_text(path: Path) -> list[str]:
    return [page.get_textpage().get_text_range() for page in pypdfium2.PdfDocument(path)]


# The sets are what they claim to be ------------------------------------------


@SETS
def test_half_should_be_paid_and_every_scenario_appears(catalog: Catalog) -> None:
    cases = load_cases(folder(catalog))
    pays = [case.expected.outcome is Outcome.PAY for case in cases]
    assert (
        len(cases)
        == {"practice": 50, "heldout": 60, "dev": 100, "dev2": 100, "final": 200}[catalog.name]
    )
    assert sum(pays) == len(cases) / 2
    assert {built.case.tags[0] for built in build(catalog)} == {
        s.replace("_", "-") for s in SCENARIOS
    }


def test_the_first_ten_practice_invoices_are_balanced() -> None:
    cases = load_cases(folder(PRACTICE))[:10]
    assert sum(case.expected.outcome is Outcome.PAY for case in cases) == 5


def parts(catalog: Catalog) -> set[object]:
    """Its vendors, designs and product wording."""
    items = [item for stock in catalog.trades.values() for item in stock]
    words = {text for item in items for text in (item.order, item.close, item.far)}
    names = {name for s in catalog.sellers for name in (s.name, s.prints_as)}
    first_names = {name.split()[0].casefold() for name in names} - {"the"}
    return names | first_names | {s.layout for s in catalog.sellers} | words


def test_no_two_sets_share_a_vendor_design_or_product() -> None:
    every = [*SCORED, train_catalog.catalog(count=10, seed=1)]
    for one, other in combinations(every, 2):
        assert not parts(one) & parts(other), (one.name, other.name)


def test_no_two_made_up_sets_sell_the_same_product_in_another_size() -> None:
    sold = {}
    for made in (train_catalog, dev_catalog, dev2_catalog, final_catalog):
        kinds = [(kinds, by_measure) for _, kinds, by_measure in made.WORDS.trades.values()]
        nouns = [noun for products, _ in kinds for each in products.values() for noun in each]
        nouns += [noun for _, by_measure in kinds for noun in by_measure]
        sold[made] = {noun.casefold() for noun in nouns}
    for one, other in combinations(sold, 2):
        assert not sold[one] & sold[other]


def punctuation(cases: list[Case]) -> Counter[str]:
    """In how many invoices each character that isn't a letter or digit has to be copied."""
    found: Counter[str] = Counter()
    for case in cases:
        truth = case.truth
        texts = [truth.vendor_name, truth.invoice_number, truth.po_number, truth.bank_account]
        texts += [line.description for line in truth.lines]
        found.update({c for text in texts if text for c in text if not c.isalnum()})
    return found


def test_training_uses_every_character_that_practice_and_development_need() -> None:
    """A model that never saw an inch mark in training doesn't know to write it as \\" in JSON."""
    count = 600
    train = punctuation([built.case for built in build(train_catalog.catalog(count, seed=1))])
    scored = [PRACTICE, dev_catalog.CATALOG, dev2_catalog.CATALOG]
    needed = punctuation([case for catalog in scored for case in load_cases(folder(catalog))])
    rare = {character for character in needed if train[character] < count / 100}
    assert not rare
    assert 0.15 <= train['"'] / count <= 0.30
    assert needed['"'] and needed["#"] and needed["'"]


def test_training_has_hundreds_of_vendors_that_each_have_their_own_design() -> None:
    sellers = train_catalog.catalog(count=10, seed=1).sellers
    assert len({s.name for s in sellers}) == len({s.layout for s in sellers}) == 600


def test_training_mixes_plain_pages_with_every_kind_that_was_misread() -> None:
    sellers = train_catalog.catalog(count=10, seed=1).sellers
    looks = [s.layout for s in sellers if isinstance(s.layout, Mixed)]
    assert len(looks) == len(sellers)
    kinds: dict[str, list[bool]] = {
        "a number with each name": [bool(look.note) for look in looks],
        "items over several rows": [bool(look.rows) for look in looks],
        "facts beside the items": [bool(look.side) for look in looks],
        "backordered column": ["back" in look.columns for look in looks],
    }
    for kind, found in kinds.items():
        assert sum(found) >= 0.05 * len(looks), kind
    plain = sum(not any(found) for found in zip(*kinds.values(), strict=True)) / len(looks)
    assert 0.25 <= plain <= 0.45


def test_training_invoices_are_readable_and_complete(tmp_path: Path) -> None:
    write_set(train_catalog.catalog(count=60, seed=7), tmp_path)
    for case in load_cases(tmp_path):
        assert missing_from_pdf(tmp_path / case.pdf, case.truth) == [], case.id
        assert check_page((tmp_path / case.pdf).read_bytes(), case.truth) == [], case.id


@pytest.mark.parametrize("pattern", ["%m/%d/%Y", "%d.%m.%Y", "%m/%d/%y"])
def test_a_date_that_could_be_read_two_ways_is_spelled_out(pattern: str) -> None:
    fields = load_cases(folder(PRACTICE))[0].truth
    for when, spelled in ((date(2026, 3, 4), True), (date(2026, 3, 14), False)):
        sheet = Sheet(
            fields.model_copy(update={"invoice_date": when}),
            ["each"],
            "",
            Style(date_format=pattern),
        )
        assert ("Mar" in day(sheet)) is spelled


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
        if len(billed) > 1:  # with one item, an order either has it or doesn't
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
