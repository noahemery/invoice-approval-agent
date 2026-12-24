"""Turns InvoiceFields into a PDF with a real text layer.

`draw_pdf` is the one function other pieces need. The layouts live in
practice_layouts.py and heldout_layouts.py.
"""

from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib.colors import Color, HexColor, black
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table

from generator.shapes import Extras, Layout, Sheet, Style
from invoice_agent.models import InvoiceFields

# Made up, like every other name here. Phone numbers are 555-01xx and web addresses end in
# .example, because both are set aside for fiction.
BUYER = ("Tamarack Works", "1400 Foundry Road, Calder Falls, OH 44998")
GREY = HexColor("#666666")


def draw_pdf(
    fields: InvoiceFields,
    layout: Layout,
    *,
    units: list[str] | None = None,
    address: str = "1 Kiln Street, Marrow Creek, OH 45998",
    style: Style | None = None,
    extras: Extras | None = None,
    extra: Callable[[Canvas, Sheet], None] | None = None,
) -> bytes:
    """Draw one invoice exactly as given, even when its sums are wrong.

    `extra` can draw anything else on the last page, such as a note or hidden text.
    """
    each = ["each"] * len(fields.lines)
    sheet = Sheet(fields, units or each, address, style or Style(), extras or Extras())
    count = Canvas(BytesIO())
    _draw(count, layout, sheet)
    count.save()
    sheet = replace(sheet, pages=count.getPageNumber() - 1)  # save() moves on to a new page
    file = BytesIO()
    canvas = Canvas(file, invariant=1)  # the same invoice always gives the same file
    canvas.setTitle("Invoice")
    canvas.setSubject("Made-up test data. Not a real invoice.")
    _draw(canvas, layout, sheet)
    if extra:
        extra(canvas, sheet)
    canvas.save()
    return file.getvalue()


def _draw(canvas: Canvas, layout: Layout, sheet: Sheet) -> None:
    layout(canvas, sheet)
    if sheet.style.conditions and sheet.extras.references:
        canvas.showPage()
        canvas.setPageSize(letter)
        write(canvas, 54, 725, "TERMS AND CONDITIONS OF SALE", "Helvetica-Bold", 11)
        y = 700.0
        for number, text in enumerate(CONDITIONS, start=1):
            y = write_wrapped(canvas, 54, y, f"{number}. {text}", 500, size=8.5) - 8


CONDITIONS = [
    "Goods remain the property of the seller until paid for in full.",
    "Shortages and damage must be reported in writing within 5 business days of delivery. After "
    "that the delivery is taken as accepted.",
    "Unused goods in their original packaging may be returned within 30 days with a return number "
    "from our office. A restocking fee of up to 20% may apply.",
    "Overdue accounts are charged 1.5% a month, or the most the law allows if that is lower.",
    "Quoted lead times are estimates. The seller isn't liable for delays caused by carriers, "
    "weather or shortages.",
    "The seller's liability is limited to replacing the goods.",
]


# How values are written -----------------------------------------------------


def money(value: Decimal, symbol: str = "$") -> str:
    return f"{symbol}{value:,.2f}"


def price(value: Decimal, symbol: str = "$") -> str:
    """At least two decimal places, and up to four when the price needs them."""
    text = f"{value:,.4f}"
    return symbol + (text[:-2] if text.endswith("00") else text)


def quantity(value: Decimal) -> str:
    return f"{value.normalize():f}"


def day(sheet: Sheet) -> str:
    """The invoice date. One like 03/04 is spelled out, since nobody could tell which is which."""
    when, style = sheet.fields.invoice_date, sheet.style.date_format
    if when is None:
        return ""
    only_digits = "%Y" not in style[:2] and not any(name in style for name in ("%b", "%B"))
    if only_digits and when.day <= 12 and when.day != when.month:
        style = "%b %d, %Y"
    return when.strftime(style)


def charges(sheet: Sheet, symbol: str = "$") -> list[tuple[str, str]]:
    """Subtotal, then tax and shipping when there are any."""
    fields = sheet.fields
    rows = [("Subtotal", money(fields.subtotal, symbol))]
    if fields.tax:
        rows.append(("Sales tax", money(fields.tax, symbol)))
    if fields.shipping:
        rows.append(("Shipping", money(fields.shipping, symbol)))
    return rows


# Drawing helpers ------------------------------------------------------------


def write(
    canvas: Canvas,
    x: float,
    y: float,
    text: str,
    font: str = "Helvetica",
    size: float = 9,
    color: Color = black,
    align: str = "left",
) -> None:
    canvas.setFont(font, size)
    canvas.setFillColor(color)
    draw = {"left": canvas.drawString, "right": canvas.drawRightString}[align]
    draw(x, y, text)


def write_wrapped(
    canvas: Canvas,
    x: float,
    y: float,
    text: str,
    width: float,
    font: str = "Helvetica",
    size: float = 9,
    color: Color = black,
) -> float:
    """Write text over as many lines as it needs. Returns where the next line goes."""
    for line in simpleSplit(text, font, size, width):
        write(canvas, x, y, line, font, size, color)
        y -= size * 1.35
    return y


def table(
    canvas: Canvas,
    x: float,
    top: float,
    rows: list[list[str]],
    widths: list[float],
    commands: list[Any],
    font: str = "Helvetica",
    size: float = 9,
    wrap_column: int = 0,
    floor: float = 0,
    next_page: Callable[[], float] | None = None,
) -> float:
    """Draw a table with one wrapping column. Returns the y position of its bottom edge.

    With `next_page`, a table that would go below `floor` carries on where `next_page` says, with
    its headings repeated.
    """
    cell = ParagraphStyle("cell", fontName=font, fontSize=size, leading=size * 1.25)
    body = [
        [
            Paragraph(escape(v).replace("\n", "<br/>"), cell) if v and i == wrap_column and r else v
            for i, v in enumerate(row)
        ]
        for r, row in enumerate(rows)
    ]
    grid: Any = Table(body, colWidths=widths, repeatRows=1)
    base: list[Any] = [("FONT", (0, 0), (-1, -1), font, size), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    grid.setStyle([*base, *commands])
    while True:
        _, height = grid.wrapOn(canvas, sum(widths), top)
        parts = grid.split(sum(widths), top - floor) if next_page else [grid]
        if len(parts) == 2:
            _, height = parts[0].wrapOn(canvas, sum(widths), top)
        elif height > top - floor and next_page:
            raise ValueError("a table row doesn't fit on the page")
        parts[0].drawOn(canvas, x, top - height)
        if len(parts) < 2 or next_page is None:
            return float(top - height)
        top, grid = next_page(), parts[1]


def with_sections(
    rows: list[list[str]], sheet: Sheet, look: list[Any], font: str
) -> tuple[list[list[str]], list[Any]]:
    """Add the headings that go above some lines, such as "Shipment 2 of 2". Row 0 is the header."""
    whole, commands = [rows[0]], list(look)
    for i, row in enumerate(rows[1:]):
        if i in sheet.extras.sections:
            at = len(whole)
            whole.append([sheet.extras.sections[i]] + [""] * (len(row) - 1))
            commands += [
                ("SPAN", (0, at), (-1, at)),
                ("FONT", (0, at), (-1, at), font, 8),
                ("ALIGN", (0, at), (-1, at), "LEFT"),
            ]
        whole.append(row)
    return whole, commands


def next_page(
    canvas: Canvas,
    sheet: Sheet,
    finish: Callable[[], None],
    size: tuple[float, float] = letter,
    margin: float = 54,
) -> Callable[[], float]:
    """Finish this page and start another one with a short heading. Returns where to go on."""

    def turn() -> float:
        finish()
        canvas.showPage()
        canvas.setPageSize(size)
        fields, style = sheet.fields, sheet.style
        top = size[1] - 52
        write(canvas, margin, top, fields.vendor_name, style.bold, 10)
        heading = f"{style.number_label} {fields.invoice_number}, continued"
        if size[0] < 500:  # no room for both on one line
            top -= 13
        write(canvas, size[0] - margin, top, heading, style.font, 9, GREY, "right")
        return top - 20

    return turn


def page_number(canvas: Canvas, sheet: Sheet, x: float, y: float, font: str) -> None:
    if sheet.extras.references:
        text = f"Page {canvas.getPageNumber()} of {sheet.pages}"
        write(canvas, x, y, text, font, 8, GREY, "right")
