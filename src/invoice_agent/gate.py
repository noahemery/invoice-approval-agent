"""The payment gate: the only code that decides whether money moves.

No model runs here. The function takes facts and returns a decision, with no
database or network access, so every rule can be tested on its own.

Each check returns the reasons it found, and an empty list means it passed.
"""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from invoice_agent.models import (
    Decision,
    GateFacts,
    InvoiceFields,
    POLine,
    POStatus,
    PurchaseOrder,
    Reason,
    Vendor,
)
from invoice_agent.policy import Policy

CENT = Decimal("0.01")
NOTHING = Decimal(0)


def decide(facts: GateFacts, policy: Policy) -> Decision:
    """Pay only when every rule passes. Otherwise escalate with every reason that applies."""
    reasons = [
        *check_vendor(facts.invoice, facts.vendor),
        *check_order(facts.invoice, facts.vendor, facts.purchase_order),
        *check_lines(facts, policy),
        *check_totals(facts.invoice),
        *check_policy(facts, policy),
    ]
    if facts.already_paid:
        reasons.append(Reason.DUPLICATE_INVOICE)
    if facts.proposal.concerns:
        reasons.append(Reason.MATCHER_CONCERN)
    return Decision.from_reasons(reasons)


def check_vendor(invoice: InvoiceFields, vendor: Vendor | None) -> list[Reason]:
    """Is this a vendor we approved, asking for payment to the account we have on file?"""
    if vendor is None:
        return [Reason.VENDOR_UNKNOWN]
    reasons = []
    if not vendor.approved:
        reasons.append(Reason.VENDOR_NOT_APPROVED)
    if invoice.bank_account != vendor.bank_account:  # a missing account doesn't match either
        reasons.append(Reason.BANK_DETAILS_MISMATCH)
    return reasons


def check_order(
    invoice: InvoiceFields, vendor: Vendor | None, order: PurchaseOrder | None
) -> list[Reason]:
    """Is there an open order from this vendor, and is it the one the invoice names?"""
    if order is None:
        return [Reason.PO_NOT_FOUND]
    reasons = []
    if order.status is not POStatus.OPEN:
        reasons.append(Reason.PO_CLOSED)
    if vendor is not None and order.vendor_id != vendor.id:
        reasons.append(Reason.PO_VENDOR_MISMATCH)
    if invoice.po_number is not None and _plain(invoice.po_number) != _plain(order.po_number):
        reasons.append(Reason.PO_NUMBER_MISMATCH)
    return reasons


def check_lines(facts: GateFacts, policy: Policy) -> list[Reason]:
    """Was every line ordered at this price, and has it arrived without being billed before?"""
    if facts.purchase_order is None:
        return []  # nothing to compare with, and check_order already escalates it
    order_lines = {line.line_no: line for line in facts.purchase_order.lines}
    matches: defaultdict[int, list[int]] = defaultdict(list)
    for match in facts.proposal.line_matches:
        matches[match.invoice_line].append(match.po_line_no)

    # A set, because two lines can break the same rule and each reason is listed once.
    reasons: set[Reason] = set()
    if any(index >= len(facts.invoice.lines) for index in matches):
        reasons.add(Reason.LINE_NOT_MATCHED)  # the matcher made up an invoice line

    billing_now: defaultdict[int, Decimal] = defaultdict(Decimal)
    for index, line in enumerate(facts.invoice.lines):
        matched = matches.get(index, [])
        if len(matched) != 1 or matched[0] not in order_lines:
            reasons.add(Reason.LINE_NOT_MATCHED)
            continue
        order_line = order_lines[matched[0]]
        billing_now[order_line.line_no] += line.quantity
        if not _price_is_close(line.unit_price, order_line, policy):
            reasons.add(Reason.PRICE_OVER_TOLERANCE)

    # Checked after adding up, because two invoice lines can bill the same order line.
    for line_no, quantity in billing_now.items():
        billed = quantity + facts.billed.get(line_no, NOTHING)
        if billed > facts.received.get(line_no, NOTHING):
            reasons.add(Reason.QUANTITY_OVER_RECEIVED)
        if billed > order_lines[line_no].quantity:
            reasons.add(Reason.QUANTITY_OVER_ORDERED)
    return sorted(reasons)


def check_totals(invoice: InvoiceFields) -> list[Reason]:
    """Does the invoice's own arithmetic work, to the cent?"""
    lines_right = all(
        (line.quantity * line.unit_price).quantize(CENT, ROUND_HALF_UP) == line.amount
        for line in invoice.lines
    )
    subtotal_right = sum(line.amount for line in invoice.lines) == invoice.subtotal
    total_right = invoice.subtotal + invoice.tax + invoice.shipping == invoice.total
    if lines_right and subtotal_right and total_right:
        return []
    return [Reason.TOTALS_DO_NOT_ADD_UP]


def check_policy(facts: GateFacts, policy: Policy) -> list[Reason]:
    """Is it inside the company's own limits, set in config/policy.toml?"""
    invoice = facts.invoice
    reasons = []
    if invoice.currency != policy.currency:  # a missing currency doesn't match either
        reasons.append(Reason.CURRENCY_NOT_SUPPORTED)
    if invoice.tax + invoice.shipping > _percent(policy.extra_charges_cap_pct, invoice.subtotal):
        reasons.append(Reason.EXTRA_CHARGES_OVER_CAP)
    # Recent payments count, so one big invoice can't be split into small ones.
    if invoice.total + facts.recent_paid_on_order > policy.payment_limit:
        reasons.append(Reason.OVER_LIMIT)
    return reasons


def _price_is_close(price: Decimal, order_line: POLine, policy: Policy) -> bool:
    allowed = _percent(policy.price_tolerance_pct, order_line.unit_price)
    return abs(price - order_line.unit_price) <= allowed


def _percent(percent: Decimal, amount: Decimal) -> Decimal:
    return amount * percent / 100


def _plain(number: str) -> str:
    return number.strip().upper()
