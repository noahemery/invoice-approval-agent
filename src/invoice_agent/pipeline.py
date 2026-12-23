"""Takes one invoice from PDF to decision. Piece 4 fills this in."""

from decimal import Decimal

from invoice_agent.models import Decision, InvoiceFields, Proposal, Reason, Shape


class PipelineResult(Shape):
    invoice_id: int | None  # null when the invoice was never saved
    fields: InvoiceFields | None  # null when reading failed
    proposal: Proposal | None  # null when matching failed
    decision: Decision
    cost_usd: Decimal
    seconds: float


async def process_invoice(pdf: bytes, source_file: str) -> PipelineResult:
    """Read, match, then let the gate decide. Any failure escalates instead of raising."""
    # Until piece 4 lands, nothing is read and everything goes to a person.
    return PipelineResult(
        invoice_id=None,
        fields=None,
        proposal=None,
        decision=Decision.from_reasons([Reason.PROCESSING_ERROR]),
        cost_usd=Decimal(0),
        seconds=0.0,
    )
