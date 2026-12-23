import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.rows import DictRow
from test_contracts import clean_facts

from invoice_agent import db
from invoice_agent.cases import Case, PastPayment, Receipt, Records, load_cases, load_records
from invoice_agent.models import Decision, Outcome
from invoice_agent.pipeline import process_invoice


def example_case() -> Case:
    facts = clean_facts()
    assert facts.vendor and facts.purchase_order
    return Case(
        id="p-001",
        pdf="pdfs/p-001.pdf",
        records=Records(
            vendors=[facts.vendor],
            purchase_orders=[
                facts.purchase_order,
                facts.purchase_order.model_copy(update={"po_number": "PO-0"}),
            ],
            receipts=[
                Receipt(
                    po_number="PO-1",
                    po_line_no=1,
                    quantity=Decimal(10),
                    received_on=date(2026, 12, 1),
                )
            ],
            past_payments=[
                PastPayment(
                    vendor_id=1,
                    invoice_number="INV-0",
                    po_number="PO-0",
                    amount=Decimal("5.00"),
                    paid_days_ago=20,
                    billed={1: Decimal(2)},
                )
            ],
        ),
        truth=facts.invoice,
        expected=Decision.from_reasons([]),
        tags=["clean"],
    )


def test_a_case_survives_being_written_and_read(tmp_path: Path) -> None:
    case = example_case()
    (tmp_path / "cases.jsonl").write_text(case.model_dump_json() + "\n")
    assert load_cases(tmp_path) == [case]


def test_records_can_be_loaded_again_and_again(admin_conn: psycopg.Connection[DictRow]) -> None:
    for _ in range(2):
        load_records(admin_conn, example_case().records)
        row = admin_conn.execute(
            "SELECT (SELECT count(*) FROM vendors) AS vendors, sum(quantity) AS billed "
            "FROM payment_lines"
        ).fetchone()
        assert row == {"vendors": 1, "billed": Decimal(2)}


def test_a_vendor_can_be_added_after_loading_records(
    admin_conn: psycopg.Connection[DictRow],
) -> None:
    # A new database starts here. This is undone with the rest of the test.
    admin_conn.execute("ALTER SEQUENCE vendors_id_seq RESTART WITH 1")
    records = example_case().records
    second = records.vendors[0].model_copy(update={"id": 2})
    load_records(admin_conn, records.model_copy(update={"vendors": [*records.vendors, second]}))
    admin_conn.execute("INSERT INTO vendors (name, bank_account) VALUES ('New', '1')")


def test_undoing_a_load_does_not_reuse_vendor_ids(database: tuple[str, str]) -> None:
    add = "INSERT INTO vendors (name, bank_account) VALUES ('New', '1') RETURNING id"
    with db.connect(database[0]) as conn:
        for _ in range(3):  # more than the example's one vendor, whose id is 1
            last = conn.execute(add).fetchone()
        conn.commit()
        load_records(conn, example_case().records)
        conn.rollback()
        new = conn.execute(add).fetchone()
        conn.rollback()
    assert last and new and new["id"] > last["id"]


def test_loading_records_refuses_a_real_database(database: tuple[str, str]) -> None:
    with (
        db.connect(make_conninfo(database[0], dbname="postgres")) as conn,
        pytest.raises(ValueError, match="_test"),
    ):
        load_records(conn, example_case().records)


def test_the_unfinished_pipeline_escalates() -> None:
    result = asyncio.run(process_invoice(b"%PDF", "a.pdf"))
    assert result.decision.outcome is Outcome.ESCALATE
