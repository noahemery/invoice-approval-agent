"""The rules-only comparison: the same reader, page check and gate, but no AI matcher.

It matches the way a careful programmer would without AI: names are compared without endings
such as "Inc", and lines by unit price. A weak comparison would make the matcher look better
than it is. The gap between the two scores is what the matcher adds.
"""

import re
from collections import defaultdict
from decimal import Decimal

from evals.score import PAGE_CHECK, Attempt, invoice_key
from invoice_agent import gate
from invoice_agent.cases import Case, CaseResult, Paid, Records
from invoice_agent.models import (
    Decision,
    GateFacts,
    InvoiceFields,
    InvoiceLine,
    LineMatch,
    POLine,
    POStatus,
    Proposal,
    PurchaseOrder,
    Reason,
)
from invoice_agent.policy import Policy

COMPANY_ENDINGS = {"inc", "llc", "ltd", "co", "corp", "company"}


def match(invoice: InvoiceFields, records: Records, policy: Policy) -> Proposal:
    """Matching by plain code. Anything ambiguous is left unmatched."""
    vendors = [v for v in records.vendors if _name(v.name) == _name(invoice.vendor_name)]
    vendor_id = vendors[0].id if len(vendors) == 1 else None
    if invoice.po_number is not None:
        orders = [
            o for o in records.purchase_orders if _digits(o.po_number) == _digits(invoice.po_number)
        ]
    else:  # the only open order of this vendor that has every line
        orders = [
            o
            for o in records.purchase_orders
            if o.vendor_id == vendor_id
            and o.status is POStatus.OPEN
            and all(_same_price(line, o, policy) for line in invoice.lines)
        ]
    order = orders[0] if len(orders) == 1 else None

    matches: list[LineMatch] = []
    for index, line in enumerate(invoice.lines):
        same = _same_price(line, order, policy) if order else []
        if len(same) > 1:  # the wording can still tell them apart
            same = [p for p in same if _plain(p.description) == _plain(line.description)]
        if len(same) == 1:
            matches.append(LineMatch(invoice_line=index, po_line_no=same[0].line_no))

    return Proposal(
        vendor_id=vendor_id,
        po_number=order.po_number if order else None,
        line_matches=matches,
        concerns=[],
        explanation="Matched by plain code, with no model.",
    )


def gather_facts(
    invoice: InvoiceFields, proposal: Proposal, records: Records, policy: Policy
) -> GateFacts:
    vendor = next((v for v in records.vendors if v.id == proposal.vendor_id), None)
    order = next((o for o in records.purchase_orders if o.po_number == proposal.po_number), None)
    on_order = [p for p in records.past_payments if order and p.po_number == order.po_number]

    received: defaultdict[int, Decimal] = defaultdict(Decimal)
    for receipt in records.receipts:
        if order and receipt.po_number == order.po_number:
            received[receipt.po_line_no] += receipt.quantity
    billed: defaultdict[int, Decimal] = defaultdict(Decimal)
    for payment in on_order:
        for line_no, quantity in payment.billed.items():
            billed[line_no] += quantity

    # The server compares with the clock, so a payment stamped exactly 30 days before
    # the case was loaded is already just outside a 30-day window. Same here.
    return GateFacts(
        invoice=invoice,
        proposal=proposal,
        vendor=vendor,
        purchase_order=order,
        received=dict(received),
        billed=dict(billed),
        already_paid=any(
            vendor
            and p.vendor_id == vendor.id
            and invoice_key(p.invoice_number) == invoice_key(invoice.invoice_number)
            for p in records.past_payments
        ),
        recent_paid_on_order=sum(
            (p.amount for p in on_order if p.paid_days_ago < policy.split_window_days),
            Decimal("0.00"),
        ),
    )


def rules_only(case: Case, agent: CaseResult, policy: Policy) -> Attempt:
    """What would have happened to the same reading of the invoice without the matcher.

    Nothing is really paid here, so the payment is the one the gate would have
    allowed. Cost and time are zero because the reading is already counted in the agent's run.
    """
    payments: list[Paid] = []
    read = agent.result.fields
    if stopped := [r for r in agent.result.decision.reasons if r in PAGE_CHECK]:
        # Plain code stopped this one before the matcher ran, so the matcher gets no credit.
        decision = Decision.from_reasons(stopped)
    elif read is None:
        decision = Decision.from_reasons([Reason.PROCESSING_ERROR])
    else:
        proposal = match(read, case.records, policy)
        facts = gather_facts(read, proposal, case.records, policy)
        decision = gate.decide(facts, policy)
        if not decision.reasons and facts.vendor and facts.purchase_order:
            payments.append(
                Paid(
                    vendor_id=facts.vendor.id,
                    invoice_number=read.invoice_number,
                    po_number=facts.purchase_order.po_number,
                    amount=read.total,
                )
            )
    return Attempt(
        case_id=case.id,
        payments=payments,
        decision=decision,
        cost_usd=Decimal(0),
        seconds=0.0,
    )


def _same_price(line: InvoiceLine, order: PurchaseOrder, policy: Policy) -> list[POLine]:
    share = policy.price_tolerance_pct / 100
    return [p for p in order.lines if abs(line.unit_price - p.unit_price) <= p.unit_price * share]


def _name(text: str) -> str:
    words = re.sub(r"[^\w\s]", "", text.casefold().replace("&", " and ")).split()
    while len(words) > 1 and words[-1] in COMPANY_ENDINGS:
        words.pop()
    return "".join(words)


def _digits(number: str) -> str:
    return re.sub(r"\D", "", number) or number


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())
