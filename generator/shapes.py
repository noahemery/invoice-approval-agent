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
    """What stays the same on every invoice from one vendor."""

    font: str = "Helvetica"
    bold: str = "Helvetica-Bold"
    accent: str = "#1f4e79"
    date_format: str = "%b %d, %Y"
    number_label: str = "Invoice no."
    order_label: str = "PO number"
    item_label: str = "Description"
    total_label: str = "Total due"
    note: str = "Payment due within 30 days. Thank you for your business."
    # Other numbers and dates to print, as (what it is, label). See `_references` in build.py.
    references: tuple[tuple[str, str], ...] = ()
    terms: str = "Net 30"
    net_days: int = 30
    item_codes: bool = False
    ordered_column: bool = False  # what was ordered, next to what is billed
    small_print: str = ""
    conditions: bool = False  # a last page of terms and conditions


@dataclass(frozen=True)
class Extras:
    """What real invoices print around the fields that matter. Empty for a bare invoice."""

    references: list[tuple[str, str]] = field(default_factory=list)  # label, value
    contact: str = ""
    remit_to: str = ""
    ship_to: tuple[str, str] | None = None
    codes: list[str] = field(default_factory=list)  # one per line, or none at all
    ordered: list[Decimal] = field(default_factory=list)  # one per line, or none at all
    sections: dict[int, str] = field(default_factory=dict)  # a heading above that line


@dataclass(frozen=True)
class Sheet:
    """What a layout needs to draw one invoice."""

    fields: InvoiceFields
    units: list[str]  # one per line, such as "box"
    address: str
    style: Style = field(default_factory=Style)
    extras: Extras = field(default_factory=Extras)
    pages: int = 1  # how many there are, for "Page 1 of 2"

    @property
    def symbol(self) -> str:
        """What goes in front of an amount. Canadian invoices often use a plain dollar sign."""
        if self.fields.currency == "USD" or self.currency_note:
            return "$"
        return f"{self.fields.currency or ''} ".lstrip()

    @property
    def currency_note(self) -> str:
        """The one place that says these aren't US dollars, on a vendor's full invoice."""
        if self.fields.currency == "CAD" and self.extras.references:
            return "All amounts are in Canadian dollars (CAD)."
        return ""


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
    family: str  # products that differ only in size or type share this
    code: str  # the vendor's own item code
    single: str = ""  # one piece out of the pack, for items sold in packs
    pack: int = 1


def family(
    order: str,
    close: str,
    far: str,
    unit: str,
    quantities: tuple[str, str, str],
    code: str,
    kinds: list[tuple[str, str, str, str]],
    single: tuple[str, int] = ("", 1),
) -> list[Item]:
    """Products that are easy to confuse. Each kind fills the blanks and has its own price."""
    low, high, step = (Decimal(q) for q in quantities)
    return [
        Item(
            order.format(in_order_words),
            close.format(in_close_words),
            far.format(in_far_words),
            unit,
            Decimal(price),
            (low, high, step),
            family=order,
            code=f"{code}{Random(order + in_order_words).randint(1000, 99999)}",
            single=single[0].format(in_order_words),
            pack=single[1],
        )
        for in_order_words, in_close_words, in_far_words, price in kinds
    ]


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
    namesakes: list[str]  # other companies on file whose names resemble a seller's
    styles: list[Style]  # sellers take these in turn
    scenarios: list[str]  # one per invoice, in the order they are numbered
    stand_ins: int = 0  # how many at the end wait to be replaced by hand-made invoices
    # Vary what the first two sets keep fixed, so a trained model can't learn it by heart: the
    # month and year, and what account and order numbers look like.
    varied: bool = False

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
