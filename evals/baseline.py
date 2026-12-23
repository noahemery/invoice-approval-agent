"""The rules-only comparison: the same reader, page check and gate, but no AI matcher.

It matches only when names and descriptions are the same apart from capitals, spaces
and punctuation. The gap between its score and the agent's is what the matcher adds.
"""

import re
from collections import defaultdict
from decimal import Decimal

from evals.score import Attempt, invoice_key
from invoice_agent import gate
from invoice_agent.cases import Case, CaseResult, Paid, Records
from invoice_agent.models import (
    Decision,
    GateFacts,
    InvoiceFields,
    LineMatch,
    Proposal,
    Reason,
)
from invoice_agent.policy import Policy

# Only the page check gives these reasons. The gate never sees the PDF.
PAGE_CHECK = {Reason.HIDDEN_TEXT, Reason.READING_MISMATCH}


def match(invoice: InvoiceFields, records: Records) -> Proposal:
    """Plain text matching. Anything ambiguous is left unmatched."""
    vendors = [v for v in records.vendors if _plain(v.name) == _plain(invoice.vendor_name)]
    orders = [o for o in records.purchase_orders if o.po_number == invoice.po_number]
    order = orders[0] if orders else None

    matches: list[LineMatch] = []
    used: set[int] = set()
    for index, line in enumerate(invoice.lines):
        same = [
            po_line.line_no
            for po_line in (order.lines if order else [])
            if _plain(po_line.description) == _plain(line.description)
            and po_line.line_no not in used
        ]
        if len(same) == 1:
            used.add(same[0])
            matches.append(LineMatch(invoice_line=index, po_line_no=same[0]))

    return Proposal(
        vendor_id=vendors[0].id if len(vendors) == 1 else None,
        po_number=order.po_number if order else None,
        line_matches=matches,
        concerns=[],
        explanation="Matched by plain text, with no model.",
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
        proposal = match(read, case.records)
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


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())
