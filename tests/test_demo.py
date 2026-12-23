from collections import Counter
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import DictRow
from starlette.testclient import TestClient

from invoice_agent import db, demo, web
from invoice_agent.models import Outcome

Conn = psycopg.Connection[DictRow]


@pytest.fixture
def demo_conn(admin_conn: Conn) -> Conn:
    """A loaded demo, undone after the test."""
    admin_conn.execute("TRUNCATE vendors, purchase_orders, invoices CASCADE")
    demo.load_demo(admin_conn)
    return admin_conn


def test_samples_show_both_outcomes() -> None:
    outcomes = Counter(case.expected.outcome for case in demo.sample_cases())
    assert outcomes[Outcome.PAY] >= 3
    assert outcomes[Outcome.ESCALATE] >= 3


def test_an_invoice_without_an_order_number_still_fits_only_one_order() -> None:
    """Putting the samples in one company must not add a second order that could match."""
    cases = demo.sample_cases()
    orders = demo.demo_records(cases).purchase_orders
    assert len({order.po_number for order in orders}) == len(orders)

    unnumbered = [case.truth for case in cases if case.truth.po_number is None]
    assert unnumbered
    for invoice in unnumbered:
        billed = {(line.quantity, line.unit_price) for line in invoice.lines}
        [match] = [
            order
            for order in orders
            if {(line.quantity, line.unit_price) for line in order.lines} == billed
        ]
        items = {line.description for line in match.lines}
        for other in orders:
            if other != match and other.vendor_id == match.vendor_id:
                assert not items & {line.description for line in other.lines}


def test_no_sample_depends_on_how_long_ago_the_demo_was_loaded() -> None:
    """The split rule looks at recent payments, so those cases would change over time."""
    tags = {tag for case in demo.sample_cases() for tag in case.tags}
    assert not tags & {"split-invoice", "second-invoice", "old-payment-outside-window"}


def test_loading_refuses_a_database_in_use(demo_conn: Conn) -> None:
    with pytest.raises(ValueError, match="already has records"):
        demo.load_demo(demo_conn)


def pay(conn: Conn, source_file: str, minutes_ago: int) -> None:
    conn.execute(
        "WITH new AS (INSERT INTO invoices (source_file) VALUES (%s) RETURNING id), "
        "paid AS (INSERT INTO payments "
        "(invoice_id, vendor_id, invoice_number, po_number, amount, paid_at) "
        "SELECT new.id, vendor_id, %s, po_number, 5, now() - make_interval(mins => %s) "
        "FROM new, (SELECT * FROM purchase_orders ORDER BY po_number LIMIT 1) AS first_order "
        "RETURNING id, po_number) "
        "INSERT INTO payment_lines SELECT id, po_number, 1, 1 FROM paid",
        [source_file, source_file, minutes_ago],
    )


def test_only_old_visitor_payments_are_undone(demo_conn: Conn) -> None:
    pay(demo_conn, "upload-old.pdf", 16)
    pay(demo_conn, "upload-new.pdf", 1)
    demo_conn.execute("SET LOCAL ROLE invoice_app")
    demo_conn.execute("SELECT undo_old_demo_payments()")
    rows = demo_conn.execute(
        "SELECT source_file FROM payments JOIN invoices ON invoices.id = invoice_id"
    ).fetchall()
    assert sorted(row["source_file"] for row in rows) == ["past payment", "upload-new.pdf"]


def test_the_app_still_cannot_delete_payments_itself(demo_conn: Conn) -> None:
    demo_conn.execute("SET LOCAL ROLE invoice_app")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        demo_conn.execute("DELETE FROM payments")


def test_no_other_account_can_undo_payments(demo_conn: Conn) -> None:
    demo_conn.execute("CREATE ROLE someone_else")
    demo_conn.execute("SET LOCAL ROLE someone_else")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        demo_conn.execute("SELECT undo_old_demo_payments()")


def test_an_ordinary_database_has_no_way_to_undo_payments(database: tuple[str, str]) -> None:
    demo.undo_old_payments(database[1])
    with db.connect(database[1]) as conn, pytest.raises(psycopg.errors.UndefinedFunction):
        conn.execute("SELECT undo_old_demo_payments()")


def test_the_page_offers_every_sample_and_nothing_else() -> None:
    client = TestClient(web.app)
    offered = client.get("/samples").json()
    assert [sample["id"] for sample in offered] == list(demo.SAMPLES)
    for sample in offered:
        assert client.get(f"/samples/{sample['id']}.pdf").content.startswith(b"%PDF-")
    assert client.get("/samples/p-004.pdf").status_code == 404
    assert client.get("/samples/..%2F..%2Fcases.jsonl").status_code == 404


def test_no_samples_are_offered_without_the_practice_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(demo, "PRACTICE", Path("nowhere"))
    assert TestClient(web.app).get("/samples").json() == []
