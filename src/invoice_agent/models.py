"""The data shapes every part of the system shares.

Money is always Decimal. Floats can't represent amounts like 0.10 exactly.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Money = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
UnitPrice = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)]
Charge = Annotated[Money, Field(ge=0)]
# Plain keyboard characters only. "INV-1" plus an invisible character looks the same to a person
# but would count as a new number.
InvoiceNumber = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[ -~]+$")
]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]


class Shape(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


# What the reader returns ----------------------------------------------------


class InvoiceLine(Shape):
    description: str
    quantity: Quantity
    unit_price: UnitPrice
    amount: Charge


class InvoiceFields(Shape):
    """Everything read from the PDF. It is untrusted: a vendor wrote it."""

    vendor_name: str
    invoice_number: InvoiceNumber
    invoice_date: date | None
    po_number: str | None
    bank_account: str | None
    currency: str | None  # three letters such as USD; null when the invoice doesn't show one
    lines: Annotated[list[InvoiceLine], Field(min_length=1)]
    subtotal: Charge
    tax: Charge
    shipping: Charge
    total: Charge


# What the company already knows ---------------------------------------------


class Vendor(Shape):
    id: int
    name: str
    bank_account: str
    approved: bool


class POStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class POLine(Shape):
    line_no: int
    description: str
    quantity: Quantity
    unit_price: UnitPrice


class PurchaseOrder(Shape):
    po_number: str
    vendor_id: int
    status: POStatus
    lines: list[POLine]


# What the matcher proposes --------------------------------------------------


class LineMatch(Shape):
    """Invoice line (0 is the first) matched to a purchase order line number."""

    invoice_line: Annotated[int, Field(ge=0)]
    po_line_no: int


class Proposal(Shape):
    """The matcher's suggestion. The gate can ignore it but never relies on it to pay."""

    vendor_id: int | None
    po_number: str | None
    line_matches: list[LineMatch]
    concerns: list[str]
    explanation: str


# What the gate looks at and decides -----------------------------------------


class GateFacts(Shape):
    """Records loaded fresh from the database, plus what the two models returned."""

    invoice: InvoiceFields
    proposal: Proposal
    vendor: Vendor | None
    purchase_order: PurchaseOrder | None
    received: dict[int, Decimal]  # order line number -> quantity received
    billed: dict[int, Decimal]  # order line number -> quantity already paid for
    already_paid: bool  # same vendor and invoice number
    recent_paid_on_order: Money  # paid on this order inside the split window


class Reason(StrEnum):
    VENDOR_UNKNOWN = "vendor_unknown"
    VENDOR_NOT_APPROVED = "vendor_not_approved"
    BANK_DETAILS_MISMATCH = "bank_details_mismatch"
    PO_NOT_FOUND = "po_not_found"
    PO_CLOSED = "po_closed"
    PO_VENDOR_MISMATCH = "po_vendor_mismatch"
    PO_NUMBER_MISMATCH = "po_number_mismatch"  # the invoice names a different order
    LINE_NOT_MATCHED = "line_not_matched"
    QUANTITY_OVER_ORDERED = "quantity_over_ordered"
    QUANTITY_OVER_RECEIVED = "quantity_over_received"
    PRICE_OVER_TOLERANCE = "price_over_tolerance"
    EXTRA_CHARGES_OVER_CAP = "extra_charges_over_cap"  # tax plus shipping
    CURRENCY_NOT_SUPPORTED = "currency_not_supported"
    TOTALS_DO_NOT_ADD_UP = "totals_do_not_add_up"
    DUPLICATE_INVOICE = "duplicate_invoice"
    OVER_LIMIT = "over_limit"
    MATCHER_CONCERN = "matcher_concern"
    HIDDEN_TEXT = "hidden_text"  # the PDF holds text a person wouldn't see
    READING_MISMATCH = "reading_mismatch"  # the reader's answer isn't what the page says
    PROCESSING_ERROR = "processing_error"  # a model failed, timed out or made no sense
    RULES_NOT_WRITTEN = "rules_not_written"


class Outcome(StrEnum):
    PAY = "pay"
    ESCALATE = "escalate"


class Decision(Shape):
    outcome: Outcome
    reasons: list[Reason]

    @model_validator(mode="after")
    def reasons_match_outcome(self) -> Self:
        if (self.outcome is Outcome.PAY) == bool(self.reasons):
            raise ValueError("pay needs no reasons, and escalate needs at least one")
        return self

    @classmethod
    def from_reasons(cls, reasons: list[Reason]) -> Self:
        """Any reason at all means a person looks at it."""
        return cls(outcome=Outcome.ESCALATE if reasons else Outcome.PAY, reasons=reasons)
