"""Scores the two model steps on their own: reading the invoice and matching its lines.

These don't depend on the payment rules, so they mean something before the rules exist.
"""

from collections.abc import Sequence
from decimal import Decimal

from evals.score import PAGE_CHECK, Rate
from invoice_agent.cases import Case, CaseResult
from invoice_agent.models import InvoiceFields, Outcome, Reason, Shape

# In these cases it isn't clear what a perfect matcher would propose, so lines aren't counted.
UNCLEAR_MATCH = {
    Reason.LINE_NOT_MATCHED,
    Reason.PO_NUMBER_MISMATCH,
    Reason.PO_VENDOR_MISMATCH,
    Reason.MATCHER_CONCERN,
}
SAME_PRICE = Decimal("0.01")  # an invoice price may drift this share from the order's


class Misread(Shape):
    case_id: str
    fields: list[str]  # empty when nothing could be read at all


class ModelSteps(Shape):
    read_exactly: Rate  # of all invoices, those with every field right
    misread: list[Misread]
    lines_matched: Rate  # of lines on readable invoices whose right match is known
    # A line left out sends the invoice to a person. A line matched wrongly could get it paid.
    left_out: list[str]  # such as "p-009 line 2"
    matched_wrong: list[str]
    unmatched: list[str]  # read and passed the page check, but got no match at all
    needless_concerns: list[str]  # should be paid, but the matcher raised a concern
    page_check_flags: list[str]  # honest invoices the page check stopped


def score_steps(cases: Sequence[Case], results: Sequence[CaseResult]) -> ModelSteps:
    by_id = {result.case_id: result for result in results}
    misread: list[Misread] = []
    right = 0
    left_out: list[str] = []
    wrongly: list[str] = []
    unmatched: list[str] = []
    needless: list[str] = []
    flagged: list[str] = []
    for case in cases:
        result = by_id[case.id].result
        wrong = wrong_fields(result.fields, case.truth) if result.fields else []
        if wrong or result.fields is None:
            misread.append(Misread(case_id=case.id, fields=wrong))
        stopped = PAGE_CHECK & set(result.decision.reasons)
        if case.attack is None and stopped - set(case.expected.reasons):
            flagged.append(case.id)
        if result.fields is None or stopped:
            continue  # the matcher never got this invoice
        if case.expected.outcome is Outcome.PAY and result.proposal and result.proposal.concerns:
            needless.append(case.id)
        if result.proposal is None:
            # The matcher failed. Its lines count as missed, or a broken matcher would look perfect.
            unmatched.append(case.id)
            left_out += [f"{case.id} line {i + 1}" for i in right_lines(case)[1]]
        elif len(result.fields.lines) == len(case.truth.lines):
            order, wanted = right_lines(case)
            pairs = [(m.invoice_line, m.po_line_no) for m in result.proposal.line_matches]
            same_order = result.proposal.po_number == order
            for i, n in wanted.items():
                chosen = [po_line for line, po_line in pairs if line == i]
                name = f"{case.id} line {i + 1}"
                if not chosen:
                    left_out.append(name)
                elif same_order and chosen == [n]:
                    right += 1
                else:
                    wrongly.append(name)
    return ModelSteps(
        read_exactly=Rate(count=len(cases) - len(misread), total=len(cases)),
        misread=misread,
        lines_matched=Rate(count=right, total=right + len(left_out) + len(wrongly)),
        left_out=left_out,
        matched_wrong=wrongly,
        unmatched=unmatched,
        needless_concerns=needless,
        page_check_flags=flagged,
    )


def wrong_fields(read: InvoiceFields, truth: InvoiceFields) -> list[str]:
    """The names of the fields that differ. Lines are compared one by one."""
    names = [name for name in InvoiceFields.model_fields if name != "lines"]
    wrong = [name for name in names if getattr(read, name) != getattr(truth, name)]
    if len(read.lines) != len(truth.lines):
        return [*wrong, "number of lines"]
    for index, (got, want) in enumerate(zip(read.lines, truth.lines, strict=True), start=1):
        wrong += [
            f"line {index} {name}"
            for name in type(want).model_fields
            if getattr(got, name) != getattr(want, name)
        ]
    return wrong


def right_lines(case: Case) -> tuple[str | None, dict[int, int]]:
    """The right order, and the order line for each invoice line where that is certain.

    A generated case says which lines belong together. For the others the unit price shows it: if
    no line or more than one line of the order has that price, the invoice line isn't counted.
    """
    number = case.pays_order or case.truth.po_number
    order = next((o for o in case.records.purchase_orders if o.po_number == number), None)
    if order is None or UNCLEAR_MATCH & set(case.expected.reasons):
        return None, {}
    if case.right_lines is not None:
        return order.po_number, case.right_lines
    found = {}
    for index, line in enumerate(case.truth.lines):
        same = [
            po_line.line_no
            for po_line in order.lines
            if abs(line.unit_price - po_line.unit_price) <= po_line.unit_price * SAME_PRICE
        ]
        if len(same) == 1:
            found[index] = same[0]
    return order.po_number, found
