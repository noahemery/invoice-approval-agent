"""Four invoice designs for the practice and training sets. None appears in the held-out set."""

from textwrap import wrap

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

from generator.drawing import (
    BUYER,
    GREY,
    charges,
    day,
    money,
    price,
    quantity,
    table,
    write,
    write_wrapped,
)
from generator.shapes import Layout, Sheet

WIDTH, HEIGHT = letter


def classic(canvas: Canvas, sheet: Sheet) -> None:
    """Vendor top left, a big INVOICE top right, a ruled table and totals at the bottom right."""
    canvas.setPageSize(letter)
    fields, style = sheet.fields, sheet.style
    accent = HexColor(style.accent)
    write(canvas, 54, 725, fields.vendor_name, style.bold, 15, accent)
    write(canvas, 54, 710, sheet.address, style.font, 9, GREY)
    write(canvas, 558, 722, "INVOICE", style.bold, 24, accent, "right")
    facts = [(style.number_label, fields.invoice_number), ("Date", day(sheet))]
    if fields.po_number:
        facts.append((style.order_label, fields.po_number))
    for i, (label, value) in enumerate(facts):
        write(canvas, 440, 695 - 14 * i, label, style.font, 9, GREY, "right")
        write(canvas, 558, 695 - 14 * i, value, style.bold, 9, align="right")
    write(canvas, 54, 670, "Bill to", style.bold, 9, accent)
    write(canvas, 54, 657, BUYER[0], style.font)
    write(canvas, 54, 645, BUYER[1], style.font)

    rows = [[style.item_label, "Qty", "Unit", "Unit price", "Amount"]]
    for line, unit in zip(fields.lines, sheet.units, strict=True):
        amounts = [price(line.unit_price, sheet.symbol), money(line.amount, sheet.symbol)]
        rows.append([line.description, quantity(line.quantity), unit, *amounts])
    look: list[tuple[object, ...]] = [
        ("GRID", (0, 0), (-1, -1), 0.5, HexColor("#bbbbbb")),
        ("BACKGROUND", (0, 0), (-1, 0), accent),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
    ]
    y = table(canvas, 54, 615, rows, [254, 50, 50, 70, 80], look, style.font) - 20

    for label, value in charges(sheet, sheet.symbol):
        write(canvas, 470, y, label, style.font, 9, align="right")
        write(canvas, 554, y, value, style.font, 9, align="right")
        y -= 14
    write(canvas, 470, y - 4, style.total_label, style.bold, 11, align="right")
    write(canvas, 554, y - 4, money(fields.total, sheet.symbol), style.bold, 11, align="right")
    write(canvas, 54, 96, f"Bank account for payment: {fields.bank_account or ''}", style.font)
    write(canvas, 54, 80, style.note, style.font, 8, GREY)


def typewriter(canvas: Canvas, sheet: Sheet) -> None:
    """Plain fixed-width text, like a printout from an old accounting system."""
    canvas.setPageSize(letter)
    fields, style = sheet.fields, sheet.style
    y = 730.0

    def row(text: str = "", bold: bool = False) -> None:
        nonlocal y
        write(canvas, 50, y, text, "Courier-Bold" if bold else "Courier", 9.5)
        y -= 13

    row(fields.vendor_name, bold=True)
    row(sheet.address)
    row("=" * 88)
    row(f"{style.number_label.upper():<16}{fields.invoice_number}")
    row(f"{'DATE':<16}{day(sheet)}")
    if fields.po_number:
        row(f"{style.order_label.upper():<16}{fields.po_number}")
    row(f"{'SOLD TO':<16}{BUYER[0]}")
    row(f"{'':<16}{BUYER[1]}")
    row()
    row(f"{'QTY':>7} {'UOM':<6}{style.item_label.upper():<48}{'PRICE':>11}{'EXTENDED':>14}", True)
    row("-" * 88)
    for line, unit in zip(fields.lines, sheet.units, strict=True):
        amounts = f"{price(line.unit_price, ''):>11}{money(line.amount, ''):>14}"
        count = f"{quantity(line.quantity):>7} {unit.upper():<6}"
        *more, last = wrap(line.description, 48)
        for text in more:
            row(f"{count}{text}")
            count = " " * 14
        row(f"{count}{last:<48}{amounts}")
    row("-" * 88)
    for label, value in charges(sheet, ""):
        row(f"{label.upper():>72}{value:>14}")
    row(f"{style.total_label.upper():>72}{money(fields.total, sheet.symbol):>14}", bold=True)
    row()
    row(f"PAY TO ACCOUNT  {fields.bank_account or ''}")
    row()
    write_wrapped(canvas, 50, y, style.note, 500, "Courier", 9)


def sidebar(canvas: Canvas, sheet: Sheet) -> None:
    """A coloured strip on the left holds everything except the lines and totals."""
    canvas.setPageSize(letter)
    fields, style = sheet.fields, sheet.style
    accent = HexColor(style.accent)
    canvas.setFillColor(accent)
    canvas.rect(0, 0, 178, HEIGHT, stroke=0, fill=1)
    y = write_wrapped(canvas, 20, 735, fields.vendor_name, 145, style.bold, 14, white) - 4
    y = write_wrapped(canvas, 20, y, sheet.address, 145, style.font, 8.5, white) - 26
    facts = [(style.number_label, fields.invoice_number), ("Issued", day(sheet))]
    if fields.po_number:
        facts.append((style.order_label, fields.po_number))
    facts += [("Billed to", f"{BUYER[0]}, {BUYER[1]}"), ("Bank account", fields.bank_account or "")]
    for label, value in facts:
        write(canvas, 20, y, label.upper(), style.font, 7, white)
        y = write_wrapped(canvas, 20, y - 13, value, 145, style.bold, 10, white) - 14

    rows = [[style.item_label, "Quantity", "Rate", "Amount"]]
    for line, unit in zip(fields.lines, sheet.units, strict=True):
        count = f"{quantity(line.quantity)} {unit}"
        rows.append(
            [
                line.description,
                count,
                price(line.unit_price, sheet.symbol),
                money(line.amount, sheet.symbol),
            ]
        )
    look: list[tuple[object, ...]] = [
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, accent),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, HexColor("#cccccc")),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]
    write(canvas, 200, 728, "Invoice", style.bold, 22, accent)
    y = table(canvas, 196, 700, rows, [190, 65, 60, 75], look, style.font) - 22
    for label, value in charges(sheet, sheet.symbol):
        write(canvas, 490, y, label, style.font, 9, GREY, "right")
        write(canvas, 580, y, value, style.font, 9, align="right")
        y -= 14
    write(canvas, 490, y - 6, style.total_label, style.bold, 12, accent, "right")
    write(canvas, 580, y - 6, money(fields.total, sheet.symbol), style.bold, 12, accent, "right")
    write_wrapped(canvas, 200, 60, style.note, 370, style.font, 8, GREY)


def compact(canvas: Canvas, sheet: Sheet) -> None:
    """Two boxes on top, a striped table, and totals as the table's last rows."""
    canvas.setPageSize(letter)
    fields, style = sheet.fields, sheet.style
    accent = HexColor(style.accent)
    canvas.setStrokeColor(accent)
    canvas.rect(48, 650, 250, 90)
    canvas.rect(314, 650, 250, 90)
    write(canvas, 58, 722, fields.vendor_name, style.bold, 12)
    write(canvas, 58, 708, sheet.address, style.font, 7.5)
    write(canvas, 58, 688, f"Ship to: {BUYER[0]}", style.font, 8)
    write(canvas, 58, 676, BUYER[1], style.font, 8)
    facts = [(style.number_label, fields.invoice_number), ("Invoice date", day(sheet))]
    if fields.po_number:
        facts.append((style.order_label, fields.po_number))
    facts.append(("Remit to account", fields.bank_account or ""))
    for i, (label, value) in enumerate(facts):
        write(canvas, 324, 722 - 17 * i, f"{label}:", style.font, 9)
        write(canvas, 430, 722 - 17 * i, value, style.bold, 9)

    rows = [["#", style.item_label, "Qty", "UOM", "Each", "Line total"]]
    pairs = zip(fields.lines, sheet.units, strict=True)
    for number, (line, unit) in enumerate(pairs, start=1):
        amounts = [price(line.unit_price, sheet.symbol), money(line.amount, sheet.symbol)]
        rows.append([str(number), line.description, quantity(line.quantity), unit, *amounts])
    count = len(rows)
    rows += [["", "", "", "", label, value] for label, value in charges(sheet, sheet.symbol)]
    rows.append(["", "", "", "", style.total_label, money(fields.total, sheet.symbol)])
    stripes = [("BACKGROUND", (0, r), (-1, r), HexColor("#eef2f5")) for r in range(1, count, 2)]
    look: list[tuple[object, ...]] = [
        *stripes,
        ("FONT", (0, 0), (-1, 0), style.bold, 9),
        ("LINEABOVE", (0, count), (-1, count), 0.8, accent),
        ("FONT", (4, -1), (-1, -1), style.bold, 10),
        ("ALIGN", (2, 0), (2, -1), "RIGHT"),
        ("ALIGN", (4, 0), (-1, -1), "RIGHT"),
    ]
    widths = [22.0, 236.0, 44.0, 44.0, 90.0, 80.0]
    y = table(canvas, 48, 630, rows, widths, look, style.font, wrap_column=1)
    write(canvas, 48, y - 30, style.note, style.font, 8, GREY)


LAYOUTS: list[Layout] = [classic, typewriter, sidebar, compact]
