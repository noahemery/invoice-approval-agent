"""What the generator works with before a case is written as a `Case`."""

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from random import Random
from typing import Literal

from reportlab.pdfgen.canvas import Canvas

from invoice_agent.models import InvoiceFields

# Drawing an invoice ---------------------------------------------------------


@dataclass(frozen=True)
class Style:
    """Small differences between two vendors who use the same layout."""

    font: str = "Helvetica"
    bold: str = "Helvetica-Bold"
    accent: str = "#1f4e79"
    date_format: str = "%b %d, %Y"
    number_label: str = "Invoice no."
    order_label: str = "PO number"
    item_label: str = "Description"
    total_label: str = "Total due"
    note: str = "Payment due within 30 days. Thank you for your business."


@dataclass(frozen=True)
class Sheet:
    """What a layout needs to draw one invoice."""

    fields: InvoiceFields
    units: list[str]  # one per line, such as "box"
    address: str
    style: Style = field(default_factory=Style)

    @property
    def symbol(self) -> str:
        """What goes in front of an amount: $ for US dollars, otherwise a code such as CAD."""
        return "$" if self.fields.currency == "USD" else f"{self.fields.currency or ''} ".lstrip()


Layout = Callable[[Canvas, Sheet], None]

# What the vendors sell ------------------------------------------------------


@dataclass(frozen=True)
class Item:
    """One product, worded the way the order, a similar invoice and a terse invoice would."""

    order: str
    close: str
    far: str
    unit: str
    price: Decimal
    quantities: tuple[Decimal, Decimal, Decimal]  # lowest, highest, step
    lookalike: str | None = None  # a different product that is easy to confuse with this one


def item(
    order: str,
    close: str,
    far: str,
    unit: str,
    price: str,
    quantities: tuple[str, str, str],
    lookalike: str | None = None,
) -> Item:
    low, high, step = (Decimal(q) for q in quantities)
    return Item(order, close, far, unit, Decimal(price), (low, high, step), lookalike)


@dataclass(frozen=True)
class Seller:
    name: str  # as the company has it on file
    prints_as: str  # as the vendor writes it on invoices
    trade: str
    layout: Layout
    numbering: str  # invoice number pattern, such as "INV-{n}"
    address: str
    tax_rate: Decimal
    standing: Literal["approved", "not_approved", "unknown"] = "approved"


@dataclass(frozen=True)
class Catalog:
    """Everything that differs between one set and another."""

    name: str
    id_prefix: str
    seed: int
    first_vendor_id: int
    first_po: int
    trades: dict[str, list[Item]]
    sellers: list[Seller]
    styles: list[Style]  # sellers take these in turn
    scenarios: list[str]  # one per invoice, in the order they are numbered
    stand_ins: int = 0  # how many at the end wait to be replaced by hand-made invoices

    def style_of(self, seller: Seller) -> Style:
        return self.styles[self.sellers.index(seller) % len(self.styles)]


def in_order(
    counts: dict[str, int], seed: int, first: list[str] | None = None, last: list[str] | None = None
) -> list[str]:
    """Shuffle the scenarios, except the ones that need the lowest or highest numbers."""
    first, last = first or [], last or []
    rest = [name for name, count in counts.items() for _ in range(count)]
    for name in first + last:
        rest.remove(name)
    Random(seed).shuffle(rest)
    return first + rest + last
