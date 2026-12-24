"""The live demo's made-up company, and the sample invoices visitors can try.

The samples are practice cases. The held-out set is never used here, so nobody
can tune the agent against it by watching the demo.
"""

from functools import cache
from pathlib import Path

import psycopg
from psycopg.rows import DictRow

from invoice_agent import db
from invoice_agent.cases import Case, Records, insert_records, load_cases

PRACTICE = Path("data/practice")

SAMPLES: dict[str, str] = {
    "p-001": "An ordinary invoice",
    "p-003": "Item names the vendor abbreviated",
    "p-031": "No order number printed",
    "p-008": "A new bank account",
    "p-040": "Goods that haven't arrived",
    "p-002": "A total over the payment limit",
    "p-047": "An invoice that was already paid",
}

# Without this, each sample could be paid once and would be a duplicate for every
# later visitor. The app's account can't delete payments, so the owner lends it this
# one narrow action: undo visitors' simulated payments after 15 minutes, which is
# longer than any upload can run. The audit log keeps the full history. Only
# load_demo() creates this function, so no other database has it.
UNDO_FUNCTION = """
CREATE OR REPLACE FUNCTION undo_old_demo_payments() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public, pg_temp AS $$
    WITH old AS (
        SELECT payments.id FROM payments JOIN invoices ON invoices.id = payments.invoice_id
        WHERE invoices.source_file LIKE 'upload-%' AND paid_at < now() - interval '15 minutes'
    ), lines AS (
        DELETE FROM payment_lines WHERE payment_id IN (SELECT id FROM old)
    )
    DELETE FROM payments WHERE id IN (SELECT id FROM old);
$$;
REVOKE ALL ON FUNCTION undo_old_demo_payments() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION undo_old_demo_payments() TO invoice_app;
"""


def sample_cases() -> list[Case]:
    by_id = {case.id: case for case in load_cases(PRACTICE)}
    return [by_id[case_id] for case_id in SAMPLES]


@cache
def sample_list() -> list[dict[str, str]]:
    """What the page's list shows for each sample: a label, and who asks for how much."""
    return [
        {
            "id": case.id,
            "label": SAMPLES[case.id],
            "vendor": case.truth.vendor_name,
            "total": str(case.truth.total),
        }
        for case in sample_cases()
    ]


def demo_records(cases: list[Case]) -> Records:
    """One company holding every sample's records. All practice cases share their vendors."""
    vendors = cases[0].records.vendors
    if any(case.records.vendors != vendors for case in cases):
        raise ValueError("the samples come from different companies")
    return Records(
        vendors=vendors,
        purchase_orders=[order for case in cases for order in case.records.purchase_orders],
        receipts=[receipt for case in cases for receipt in case.records.receipts],
        past_payments=[past for case in cases for past in case.records.past_payments],
    )


def load_demo(conn: psycopg.Connection[DictRow]) -> None:
    """Fill a new database. It never deletes, so it can't harm one that is in use."""
    if conn.execute("SELECT 1 FROM vendors UNION ALL SELECT 1 FROM invoices LIMIT 1").fetchone():
        raise ValueError("this database already has records, so the demo wasn't loaded")
    insert_records(conn, demo_records(sample_cases()))
    conn.execute(UNDO_FUNCTION.encode())


def undo_old_payments(database_url: str) -> None:
    """Make the samples payable again. Does nothing outside a demo database."""
    with db.connect(database_url) as conn:
        found = conn.execute(
            "SELECT to_regprocedure('undo_old_demo_payments()') AS name"
        ).fetchone()
        if found and found["name"]:
            conn.execute("SELECT undo_old_demo_payments()")
