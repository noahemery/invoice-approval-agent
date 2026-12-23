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


def test_the_app_can_do_exactly_this_and_nothing_else(admin_conn: Conn) -> None:
    rows = admin_conn.execute(
        "SELECT table_name, privilege_type, "
        "array_agg(column_name::text ORDER BY column_name) AS columns "
        "FROM information_schema.column_privileges "
        "WHERE grantee = 'invoice_app' AND privilege_type <> 'SELECT' "
        "GROUP BY table_name, privilege_type"
    ).fetchall()
    can_write = {(row["table_name"], row["privilege_type"]) for row in rows}
    new_rows_only = ["audit_log", "escalations", "invoices", "payment_lines", "payments"]
    assert can_write == {
        *((table, "INSERT") for table in [*new_rows_only, "proposals"]),
        # A plain counter for the public page's daily limit, so it has to be changeable.
        ("daily_uploads", "INSERT"),
        ("daily_uploads", "UPDATE"),
    }

    audit = next(row for row in rows if row["table_name"] == "audit_log")
    assert audit["columns"] == ["allowed", "arguments", "caller", "invoice_id", "result", "tool"]

    whole_table = admin_conn.execute(
        "SELECT DISTINCT privilege_type FROM information_schema.table_privileges "
        "WHERE grantee = 'invoice_app'"
    ).fetchall()
    assert {row["privilege_type"] for row in whole_table} == {"SELECT", "INSERT"}


def test_setup_removes_permissions_that_were_added_by_hand(database: tuple[str, str]) -> None:
    with db.connect(database[0]) as conn:
        conn.execute("GRANT DELETE ON payments TO invoice_app")
    db.set_up(*database)
    with db.connect(database[1]) as app, pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute("DELETE FROM payments")


def test_a_new_vendor_is_not_approved(admin_conn: Conn) -> None:
    row = admin_conn.execute(
        "INSERT INTO vendors (name, bank_account) VALUES ('A', '1') RETURNING approved"
    ).fetchone()
    assert row == {"approved": False}


class Ledger:
    """Two vendors, each with one order, and a way to try payments."""

    def __init__(self, conn: Conn) -> None:
        self.conn = conn
        self.vendors = [
            self._id("INSERT INTO vendors (name, bank_account) VALUES ('A', '1') RETURNING id")
            for _ in range(2)
        ]
        for n, vendor in enumerate(self.vendors):
            conn.execute("INSERT INTO purchase_orders VALUES (%s, %s, 'open')", [f"T-{n}", vendor])

    def _id(self, query: str, *values: object) -> int:
        row = self.conn.execute(query.encode(), values).fetchone()
        assert row is not None
        return int(row["id"])

    def invoice(self) -> int:
        return self._id("INSERT INTO invoices (source_file) VALUES ('a.pdf') RETURNING id")

    def pay(self, number: str, *, invoice: int | None = None, order: str = "T-0") -> int:
        return self._id(
            "INSERT INTO payments (invoice_id, vendor_id, invoice_number, po_number, amount) "
            "VALUES (%s, %s, %s, %s, 5) RETURNING id",
            invoice or self.invoice(),
            self.vendors[0],
            number,
            order,
        )


@pytest.mark.parametrize("number", ["INV-1", "inv-1", "INV-1 ", "INV -1"])
def test_the_same_invoice_cannot_be_paid_twice(admin_conn: Conn, number: str) -> None:
    ledger = Ledger(admin_conn)
    ledger.pay("INV-1")
    with pytest.raises(psycopg.errors.UniqueViolation):
        ledger.pay(number)


def test_one_saved_invoice_cannot_be_paid_under_two_numbers(admin_conn: Conn) -> None:
    ledger = Ledger(admin_conn)
    invoice = ledger.invoice()
    ledger.pay("INV-1", invoice=invoice)
    with pytest.raises(psycopg.errors.UniqueViolation):
        ledger.pay("INV-2", invoice=invoice)


def test_a_payment_needs_an_invoice_number(admin_conn: Conn) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        Ledger(admin_conn).pay("  ")


def test_a_vendor_cannot_be_paid_on_another_vendors_order(admin_conn: Conn) -> None:
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        Ledger(admin_conn).pay("INV-1", order="T-1")
