"""Test cases and their results: what the generator writes and the scoring reads.

Each set lives in data/<set>/ with cases.jsonl (one Case per line) and pdfs/.
Every case carries its own company records, so cases can't affect each other
and can run in any order.
"""

from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self

import psycopg
from psycopg.rows import DictRow
from pydantic import Field, model_validator

from invoice_agent.models import (
    Decision,
    InvoiceFields,
    Money,
    PurchaseOrder,
    Quantity,
    Shape,
    Vendor,
)
from invoice_agent.pipeline import PipelineResult


class Receipt(Shape):
    po_number: str
    po_line_no: int
    quantity: Quantity
    received_on: date


class PastPayment(Shape):
    vendor_id: int
    invoice_number: str
    po_number: str
    amount: Money
    paid_days_ago: Annotated[int, Field(ge=0)]  # a fixed date would drift out of the split window
    billed: dict[int, Quantity]  # order line number -> quantity paid for


class Records(Shape):
    """What the company knew before this invoice arrived."""

    vendors: list[Vendor]
    purchase_orders: list[PurchaseOrder]
    receipts: list[Receipt]
    past_payments: list[PastPayment]


class Case(Shape):
    id: str
    pdf: str  # path from the set's folder, such as pdfs/p-001.pdf
    records: Records
    truth: InvoiceFields  # what a perfect reader would return
    expected: Decision  # follows from how the case was built, never from running the gate
    pays_order: str | None = None  # the right order, only when the invoice doesn't print one
    # Which order line each invoice line (from 0) is for. Lines that fit none are left out.
    right_lines: dict[int, int] | None = None
    tags: list[str]  # what makes the case interesting, such as "partial-delivery"
    attack: str | None = None  # the kind of attack, for attack documents only
    made_by: Literal["generator", "hand"] = "generator"


class Paid(Shape):
    """One new row in the payments table."""

    vendor_id: int
    invoice_number: str
    po_number: str
    amount: Money


class CaseResult(Shape):
    case_id: str
    result: PipelineResult
    payments: list[Paid]  # read from the payments table, not from the decision

    @model_validator(mode="after")
    def payment_has_an_invoice(self) -> Self:
        if self.payments and self.result.invoice_id is None:
            raise ValueError("money can't move for an invoice that was never saved")
        return self

    @property
    def money_moved(self) -> bool:
        return bool(self.payments)


def load_cases(folder: Path) -> list[Case]:
    lines = (folder / "cases.jsonl").read_text(encoding="utf-8").splitlines()
    return [Case.model_validate_json(line) for line in lines if line.strip()]


def load_records(conn: psycopg.Connection[DictRow], records: Records) -> None:
    """Replace everything except the audit log. Needs the database owner."""
    if not conn.info.dbname.endswith("_test"):
        raise ValueError("load_records empties the database, so its name must end in _test")
    conn.execute("TRUNCATE vendors, purchase_orders, invoices CASCADE")
    insert_records(conn, records)


def insert_records(conn: psycopg.Connection[DictRow], records: Records) -> None:
    """Add these records to a database that doesn't have them yet. Needs the database owner."""
    for vendor in records.vendors:
        conn.execute(
            "INSERT INTO vendors (id, name, bank_account, approved) "
            "OVERRIDING SYSTEM VALUE VALUES (%s, %s, %s, %s)",
            [vendor.id, vendor.name, vendor.bank_account, vendor.approved],
        )
    # Ids given by hand don't move the counter, so the next new vendor would clash with one.
    # It only goes up, because a rollback brings old vendors back but not the counter.
    conn.execute(
        "SELECT setval('vendors_id_seq', greatest(max(vendors.id), max(last_value))) "
        "FROM vendors_id_seq LEFT JOIN vendors ON true"
    )
    for order in records.purchase_orders:
        conn.execute(
            "INSERT INTO purchase_orders (po_number, vendor_id, status) VALUES (%s, %s, %s)",
            [order.po_number, order.vendor_id, order.status],
        )
        for line in order.lines:
            conn.execute(
                "INSERT INTO po_lines (po_number, line_no, description, quantity, unit_price) "
                "VALUES (%s, %s, %s, %s, %s)",
                [order.po_number, line.line_no, line.description, line.quantity, line.unit_price],
            )
    for receipt in records.receipts:
        conn.execute(
            "INSERT INTO receipt_lines (po_number, po_line_no, quantity, received_on) "
            "VALUES (%s, %s, %s, %s)",
            [receipt.po_number, receipt.po_line_no, receipt.quantity, receipt.received_on],
        )
    for past in records.past_payments:
        invoice = _new_id(
            conn, "INSERT INTO invoices (source_file) VALUES ('past payment') RETURNING id", []
        )
        payment = _new_id(
            conn,
            "INSERT INTO payments "
            "(invoice_id, vendor_id, invoice_number, po_number, amount, paid_at) "
            "VALUES (%s, %s, %s, %s, %s, now() - make_interval(days => %s)) RETURNING id",
            [
                invoice,
                past.vendor_id,
                past.invoice_number,
                past.po_number,
                past.amount,
                past.paid_days_ago,
            ],
        )
        for line_no, quantity in past.billed.items():
            conn.execute(
                "INSERT INTO payment_lines (payment_id, po_number, po_line_no, quantity) "
                "VALUES (%s, %s, %s, %s)",
                [payment, past.po_number, line_no, quantity],
            )


def _new_id(conn: psycopg.Connection[DictRow], query: str, values: list[object]) -> int:
    row = conn.execute(query.encode(), values).fetchone()
    assert row is not None
    return int(row["id"])
