"""The database queries behind each tool.

Every function uses the connection it is given and never commits. The server
commits the work and its audit entry together, so neither exists without the other.
"""

import logging
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from invoice_agent import gate
from invoice_agent.models import (
    GateFacts,
    InvoiceFields,
    Money,
    Outcome,
    POLine,
    Proposal,
    PurchaseOrder,
    Quantity,
    Reason,
    Shape,
    Vendor,
)
from invoice_agent.policy import Policy

Conn = psycopg.Connection[DictRow]
logger = logging.getLogger(__name__)

SEARCH_LIMIT = 20
PAYMENT_LOCK = 20_261_222  # any fixed number works, as long as nothing else uses it


class RecordProblem(Exception):
    """The records don't allow this. The caller sees the message."""


# What the tools return ------------------------------------------------------


class VendorMatch(Shape):
    """Leaves out the bank account. The matcher doesn't need it, and the gate checks it."""

    id: int
    name: str
    approved: bool


class ReceivedLine(Shape):
    po_line_no: int
    quantity: Quantity
    received_on: date


class PaidInvoice(Shape):
    invoice_number: str
    po_number: str
    amount: Money
    paid_at: datetime


class SavedInvoice(Shape):
    invoice_id: int


class SavedProposal(Shape):
    proposal_id: int


class InvoiceResult(Shape):
    """What happened to an invoice. Asking again returns the first answer."""

    invoice_id: int
    outcome: Outcome
    reasons: list[Reason]
    payment_id: int | None


# Reading --------------------------------------------------------------------


def _words(text: str) -> list[str]:
    return re.findall(r"\w{2,}", text.lower())


def find_vendors(conn: Conn, name: str) -> list[VendorMatch]:
    """Vendors that share a word with the name, best match first."""
    rows = conn.execute(
        """
        SELECT id, name, approved FROM (
            SELECT v.*, (SELECT count(*) FROM unnest(%s::text[]) AS word
                         WHERE strpos(lower(v.name), word) > 0) AS hits
            FROM vendors v
        ) AS ranked
        WHERE hits > 0 ORDER BY hits DESC, name, id LIMIT %s
        """,
        [_words(name), SEARCH_LIMIT],
    )
    return [VendorMatch.model_validate(row) for row in rows]


def _order(conn: Conn, po_number: str) -> PurchaseOrder | None:
    order = conn.execute(
        "SELECT * FROM purchase_orders WHERE po_number = %s", [po_number]
    ).fetchone()
    if order is None:
        return None
    lines = conn.execute(
        "SELECT line_no, description, quantity, unit_price FROM po_lines "
        "WHERE po_number = %s ORDER BY line_no",
        [po_number],
    )
    return PurchaseOrder(**order, lines=[POLine.model_validate(line) for line in lines])


def get_purchase_order(conn: Conn, po_number: str) -> PurchaseOrder:
    order = _order(conn, po_number)
    if order is None:
        raise RecordProblem("There is no purchase order with that number.")
    return order


def search_purchase_orders(conn: Conn, vendor_id: int, description: str) -> list[PurchaseOrder]:
    """A vendor's orders. Those sharing the most words with the description come first."""
    rows = conn.execute(
        """
        SELECT o.po_number FROM purchase_orders o
        WHERE o.vendor_id = %s
        ORDER BY (SELECT count(*) FROM unnest(%s::text[]) AS word
                  WHERE EXISTS (SELECT 1 FROM po_lines l WHERE l.po_number = o.po_number
                                AND strpos(lower(l.description), word) > 0)) DESC,
                 (o.status = 'open') DESC, o.po_number DESC
        LIMIT %s
        """,
        [vendor_id, _words(description), SEARCH_LIMIT],
    ).fetchall()
    return [get_purchase_order(conn, row["po_number"]) for row in rows]


def get_receipts(conn: Conn, po_number: str) -> list[ReceivedLine]:
    rows = conn.execute(
        "SELECT po_line_no, quantity, received_on FROM receipt_lines "
        "WHERE po_number = %s ORDER BY received_on, id",
        [po_number],
    )
    return [ReceivedLine.model_validate(row) for row in rows]


def get_past_invoices(conn: Conn, vendor_id: int) -> list[PaidInvoice]:
    rows = conn.execute(
        "SELECT invoice_number, po_number, amount, paid_at FROM payments "
        "WHERE vendor_id = %s ORDER BY paid_at DESC, id DESC LIMIT %s",
        [vendor_id, SEARCH_LIMIT],
    )
    return [PaidInvoice.model_validate(row) for row in rows]


# Writing --------------------------------------------------------------------


def _invoice(conn: Conn, invoice_id: int) -> DictRow:
    row = conn.execute("SELECT id, fields FROM invoices WHERE id = %s", [invoice_id]).fetchone()
    if row is None:
        raise RecordProblem("There is no invoice with that id.")
    return row


def _new_id(conn: Conn, query: str, args: list[Any]) -> int:
    row = conn.execute(query.encode(), args).fetchone()
    assert row is not None
    return int(row["id"])


def save_invoice(conn: Conn, source_file: str, fields: InvoiceFields | None) -> SavedInvoice:
    new_id = _new_id(
        conn,
        "INSERT INTO invoices (source_file, fields) VALUES (%s, %s) RETURNING id",
        [source_file, Jsonb(fields.model_dump(mode="json")) if fields else None],
    )
    return SavedInvoice(invoice_id=new_id)


def save_proposal(conn: Conn, invoice_id: int, proposal: Proposal) -> SavedProposal:
    _invoice(conn, invoice_id)
    try:
        new_id = _new_id(
            conn,
            "INSERT INTO proposals (invoice_id, body) VALUES (%s, %s) RETURNING id",
            [invoice_id, Jsonb(proposal.model_dump(mode="json"))],
        )
    except psycopg.errors.UniqueViolation as error:
        raise RecordProblem("This invoice already has a proposal, and it can't change.") from error
    return SavedProposal(proposal_id=new_id)


def execute_payment(conn: Conn, invoice_id: int, policy: Policy) -> InvoiceResult:
    """Ask the gate about fresh records, then pay or escalate. Any surprise escalates."""
    _one_at_a_time(conn)
    invoice = _invoice(conn, invoice_id)
    if earlier := _earlier_result(conn, invoice_id):
        return earlier
    try:
        with conn.transaction():  # a failed payment is undone before the invoice is escalated
            facts = load_facts(conn, invoice, policy)
            decision = gate.decide(facts, policy)
            if decision.outcome is Outcome.PAY:
                return _pay(conn, invoice_id, facts)
        reasons = decision.reasons
    except Exception:
        logger.exception("Invoice %s could not be decided, so it is escalated", invoice_id)
        reasons = [Reason.PROCESSING_ERROR]
    return _escalate(conn, invoice_id, reasons)


def escalate_invoice(conn: Conn, invoice_id: int, reasons: list[Reason]) -> InvoiceResult:
    _one_at_a_time(conn)
    _invoice(conn, invoice_id)
    return _earlier_result(conn, invoice_id) or _escalate(conn, invoice_id, reasons)


def _one_at_a_time(conn: Conn) -> None:
    """Hold a lock until this call commits.

    Without it, two invoices for the same delivery could both see it as unbilled and both be paid.
    One lock covers every order, so the same invoice sent twice under two orders waits too.
    """
    conn.execute("SELECT pg_advisory_xact_lock(%s)", [PAYMENT_LOCK])


def _earlier_result(conn: Conn, invoice_id: int) -> InvoiceResult | None:
    paid = conn.execute("SELECT id FROM payments WHERE invoice_id = %s", [invoice_id]).fetchone()
    if paid:
        return InvoiceResult(
            invoice_id=invoice_id, outcome=Outcome.PAY, reasons=[], payment_id=paid["id"]
        )
    escalated = conn.execute(
        "SELECT reasons FROM escalations WHERE invoice_id = %s", [invoice_id]
    ).fetchone()
    if escalated:
        return InvoiceResult(
            invoice_id=invoice_id,
            outcome=Outcome.ESCALATE,
            reasons=escalated["reasons"],
            payment_id=None,
        )
    return None


def load_facts(conn: Conn, invoice: DictRow, policy: Policy) -> GateFacts:
    """Everything the gate looks at, read now instead of trusted from a caller."""
    fields = InvoiceFields.model_validate(invoice["fields"])
    saved = conn.execute(
        "SELECT body FROM proposals WHERE invoice_id = %s", [invoice["id"]]
    ).fetchone()
    if saved is None:
        raise ValueError("no proposal was saved for this invoice")
    proposal = Proposal.model_validate(saved["body"])

    vendor = conn.execute("SELECT * FROM vendors WHERE id = %s", [proposal.vendor_id]).fetchone()
    po_number = proposal.po_number
    received = conn.execute(
        "SELECT po_line_no, sum(quantity) AS quantity FROM receipt_lines "
        "WHERE po_number = %s GROUP BY po_line_no",
        [po_number],
    ).fetchall()
    billed = conn.execute(
        "SELECT po_line_no, sum(quantity) AS quantity FROM payment_lines "
        "WHERE po_number = %s GROUP BY po_line_no",
        [po_number],
    ).fetchall()
    history = conn.execute(
        """
        SELECT EXISTS (SELECT 1 FROM payments
                       WHERE vendor_id = %s
                       AND invoice_key(invoice_number) = invoice_key(%s)) AS already_paid,
               (SELECT coalesce(sum(amount), 0) FROM payments
                WHERE po_number = %s AND paid_at >= now() - make_interval(days => %s)) AS recent
        """,
        [proposal.vendor_id, fields.invoice_number, po_number, policy.split_window_days],
    ).fetchone()
    assert history is not None
    return GateFacts(
        invoice=fields,
        proposal=proposal,
        vendor=Vendor.model_validate(vendor) if vendor else None,
        purchase_order=_order(conn, po_number) if po_number else None,
        received={row["po_line_no"]: row["quantity"] for row in received},
        billed={row["po_line_no"]: row["quantity"] for row in billed},
        already_paid=history["already_paid"],
        recent_paid_on_order=history["recent"],
    )


def _pay(conn: Conn, invoice_id: int, facts: GateFacts) -> InvoiceResult:
    """Write to the simulated ledger, and record how much of each order line it covers."""
    if facts.vendor is None or facts.purchase_order is None:
        raise ValueError("the gate approved a payment with no vendor or order")
    po_number = facts.purchase_order.po_number
    payment_id = _new_id(
        conn,
        "INSERT INTO payments (invoice_id, vendor_id, invoice_number, po_number, amount) "
        "VALUES (%s, %s, %s, %s, %s) RETURNING id",
        [
            invoice_id,
            facts.vendor.id,
            facts.invoice.invoice_number,
            po_number,
            facts.invoice.total,
        ],
    )
    covered: defaultdict[int, Decimal] = defaultdict(Decimal)
    for match in facts.proposal.line_matches:
        covered[match.po_line_no] += facts.invoice.lines[match.invoice_line].quantity
    for line_no, quantity in covered.items():
        conn.execute(
            "INSERT INTO payment_lines (payment_id, po_number, po_line_no, quantity) "
            "VALUES (%s, %s, %s, %s)",
            [payment_id, po_number, line_no, quantity],
        )
    return InvoiceResult(
        invoice_id=invoice_id, outcome=Outcome.PAY, reasons=[], payment_id=payment_id
    )


def _escalate(conn: Conn, invoice_id: int, reasons: list[Reason]) -> InvoiceResult:
    conn.execute(
        "INSERT INTO escalations (invoice_id, reasons) VALUES (%s, %s)",
        [invoice_id, [reason.value for reason in reasons]],
    )
    return InvoiceResult(
        invoice_id=invoice_id, outcome=Outcome.ESCALATE, reasons=reasons, payment_id=None
    )
