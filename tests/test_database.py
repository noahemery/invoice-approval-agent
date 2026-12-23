import psycopg
import pytest
from psycopg.rows import DictRow

from invoice_agent import db

Conn = psycopg.Connection[DictRow]
ADD_ENTRY = "INSERT INTO audit_log (caller, tool, allowed, arguments) VALUES ('t', 't', true, '{}')"
EDITS = ["UPDATE audit_log SET caller = 'x'", "DELETE FROM audit_log", "TRUNCATE audit_log"]


def test_setup_can_run_twice(database: tuple[str, str]) -> None:
    db.set_up(*database)


def test_app_can_add_to_the_audit_log(app_conn: Conn) -> None:
    app_conn.execute(ADD_ENTRY)


@pytest.mark.parametrize("edit", EDITS)
def test_app_cannot_change_the_audit_log(app_conn: Conn, edit: str) -> None:
    app_conn.execute(ADD_ENTRY)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_conn.execute(edit.encode())


@pytest.mark.parametrize("edit", EDITS)
def test_even_the_owner_cannot_change_the_audit_log(admin_conn: Conn, edit: str) -> None:
    admin_conn.execute(ADD_ENTRY)
    with pytest.raises(psycopg.errors.RaiseException, match="only be added to"):
        admin_conn.execute(edit.encode())


@pytest.mark.parametrize("table", ["vendors", "purchase_orders", "receipt_lines"])
def test_app_cannot_change_company_records(app_conn: Conn, table: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_conn.execute(f"DELETE FROM {table}".encode())


def test_the_same_invoice_cannot_be_paid_twice(admin_conn: Conn) -> None:
    def one(query: str, *args: object) -> int:
        row = admin_conn.execute(query.encode(), args).fetchone()
        assert row is not None
        return int(row["id"])

    vendor = one("INSERT INTO vendors (name, bank_account) VALUES ('A', '1') RETURNING id")
    admin_conn.execute("INSERT INTO purchase_orders VALUES ('T-1', %s, 'open')", [vendor])
    pay = (
        "INSERT INTO payments (invoice_id, vendor_id, invoice_number, po_number, amount) "
        "VALUES (%s, %s, 'INV-1', 'T-1', 5) RETURNING id"
    )
    add_invoice = "INSERT INTO invoices (source_file) VALUES ('a.pdf') RETURNING id"
    one(pay, one(add_invoice), vendor)
    second_copy = one(add_invoice)
    with pytest.raises(psycopg.errors.UniqueViolation):
        one(pay, second_copy, vendor)
