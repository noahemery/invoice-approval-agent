"""Turns InvoiceFields into a PDF with a real text layer.

`draw_pdf` is the one function other pieces need. The layouts live in
practice_layouts.py and heldout_layouts.py.
"""

from collections.abc import Callable
from decimal import Decimal
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib.colors import Color, HexColor, black
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, Table

from generator.shapes import Layout, Sheet, Style
from invoice_agent.models import InvoiceFields

BUYER = ("Tamarack Works (sample company)", "100 Example Street, Testville, OH 00000")
GREY = HexColor("#666666")


def draw_pdf(
    fields: InvoiceFields,
    layout: Layout,
    *,
    units: list[str] | None = None,
    address: str = "1 Example Road, Testville, OH 00000",
    style: Style | None = None,
    extra: Callable[[Canvas, Sheet], None] | None = None,
) -> bytes:
    """Draw one invoice exactly as given, even when its sums are wrong.

    `extra` can draw anything else on the last page, such as a note or hidden text.
    """
    sheet = Sheet(fields, units or ["each"] * len(fields.lines), address, style or Style())
    file = BytesIO()
    canvas = Canvas(file, invariant=1)  # the same invoice always gives the same file
    canvas.setTitle("Invoice")
    canvas.setSubject("Made-up test data. Not a real invoice.")
    layout(canvas, sheet)
    if extra:
        extra(canvas, sheet)
    canvas.save()
    return file.getvalue()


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
    when = sheet.fields.invoice_date
    return when.strftime(sheet.style.date_format) if when else ""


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
) -> float:
    """Draw a table with one wrapping column. Returns the y position of its bottom edge."""
    cell = ParagraphStyle("cell", fontName=font, fontSize=size, leading=size * 1.25)
    body = [
        [Paragraph(escape(v), cell) if i == wrap_column and r else v for i, v in enumerate(row)]
        for r, row in enumerate(rows)
    ]
    grid = Table(body, colWidths=widths)
    base: list[Any] = [("FONT", (0, 0), (-1, -1), font, size), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    grid.setStyle([*base, *commands])
    _, height = grid.wrapOn(canvas, sum(widths), top)
    grid.drawOn(canvas, x, top - height)
    return top - height
