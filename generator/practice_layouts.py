"""Four invoice designs for the practice and training sets. None appears in the held-out set."""

from collections.abc import Callable
from textwrap import wrap
from typing import Any

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen.canvas import Canvas

from generator.drawing import (
    BUYER,
    GREY,
    charges,
    day,
    money,
    page_number,
    price,
    quantity,
    table,
    with_sections,
    write,
    write_wrapped,
)
from generator.shapes import Layout, Sheet

WIDTH, HEIGHT = letter
FLOOR = 112.0  # tables stop here, above the small print
FORM_FLOOR = 250.0  # a vendor's own form has a fixed space for lines, then a second page


def _next_page(canvas: Canvas, sheet: Sheet, finish: Callable[[], None]) -> Callable[[], float]:
    """Finish this page and start another one with a short heading."""

    def turn() -> float:
        finish()
        canvas.showPage()
        canvas.setPageSize(letter)
        fields, style = sheet.fields, sheet.style
        write(canvas, 54, 740, fields.vendor_name, style.bold, 10)
        heading = f"{style.number_label} {fields.invoice_number}, continued"
        write(canvas, 558, 740, heading, style.font, 9, GREY, "right")
        return 720

    return turn


def classic(canvas: Canvas, sheet: Sheet) -> None:
    """Vendor top left, a big INVOICE top right, a ruled table and totals at the bottom right."""
    canvas.setPageSize(letter)
    fields, style, extras = sheet.fields, sheet.style, sheet.extras
    accent = HexColor(style.accent)
    write(canvas, 54, 725, fields.vendor_name, style.bold, 15, accent)
    write(canvas, 54, 710, sheet.address, style.font, 9, GREY)
    write(canvas, 54, 698, extras.contact, style.font, 8, GREY)
    write(canvas, 558, 722, "INVOICE", style.bold, 24, accent, "right")
    facts = [(style.number_label, fields.invoice_number), ("Date", day(sheet))]
    if fields.po_number:
        facts.append((style.order_label, fields.po_number))
    facts[1:1] = extras.references[:2]  # other numbers sit between the ones that matter
    facts += extras.references[2:]
    for i, (label, value) in enumerate(facts):
        write(canvas, 440, 695 - 13 * i, label, style.font, 9, GREY, "right")
        write(canvas, 558, 695 - 13 * i, value, style.bold, 9, align="right")
    write(canvas, 54, 670, "Bill to", style.bold, 9, accent)
    write(canvas, 54, 657, BUYER[0], style.font)
    write(canvas, 54, 645, BUYER[1], style.font)
    top = 615.0
    if extras.ship_to:
        write(canvas, 54, 628, "Ship to", style.bold, 9, accent)
        write(canvas, 54, 615, extras.ship_to[0], style.font)
        write(canvas, 54, 603, extras.ship_to[1], style.font, 8)
        top = min(582.0, 695 - 13 * len(facts))

    codes, ordered = ["Item no."] * bool(extras.codes), ["Ordered"] * bool(extras.ordered)
    billed = "Shipped" if ordered else "Qty"
    rows = [[*codes, style.item_label, *ordered, billed, "Unit", "Unit price", "Amount"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                *extras.codes[i : i + 1],
                line.description,
                *map(quantity, extras.ordered[i : i + 1]),
                quantity(line.quantity),
                unit,
                price(line.unit_price, sheet.symbol),
                money(line.amount, sheet.symbol),
            ]
        )
    look: list[Any] = [
        ("GRID", (0, 0), (-1, -1), 0.5, HexColor("#bbbbbb")),
        ("BACKGROUND", (0, 0), (-1, 0), accent),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("ALIGN", (len(codes) + 1, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    text_width = 254.0 - 58 * len(codes) - 46 * len(ordered)
    widths = [58.0] * len(codes) + [text_width] + [46.0] * len(ordered) + [50.0, 50, 70, 80]

    def finish() -> None:
        page_number(canvas, sheet, 558, 40, style.font)

    turn = _next_page(canvas, sheet, finish)
    floor = FORM_FLOOR if extras.references else FLOOR
    y = table(canvas, 54, top, rows, widths, look, style.font, 9, len(codes), floor, turn) - 20
    if y < FLOOR + 14 * 4:
        y = turn() - 20
    for label, value in charges(sheet, sheet.symbol):
        write(canvas, 470, y, label, style.font, 9, align="right")
        write(canvas, 554, y, value, style.font, 9, align="right")
        y -= 14
    write(canvas, 470, y - 4, style.total_label, style.bold, 11, align="right")
    write(canvas, 554, y - 4, money(fields.total, sheet.symbol), style.bold, 11, align="right")
    write(canvas, 54, 96, f"Bank account for payment: {fields.bank_account or ''}", style.font)
    write(canvas, 54, 80, style.note, style.font, 8, GREY)
    if extras.remit_to:
        write(canvas, 54, 68, f"Checks to: {extras.remit_to}", style.font, 8, GREY)
    write(canvas, 54, 56, style.small_print, style.font, 7, GREY)
    write(canvas, 54, 44, sheet.currency_note, style.font, 8, GREY)
    finish()


def typewriter(canvas: Canvas, sheet: Sheet) -> None:
    """Plain fixed-width text, like a printout from an old accounting system."""
    canvas.setPageSize(letter)
    fields, style, extras = sheet.fields, sheet.style, sheet.extras
    y = 730.0

    def finish() -> None:
        page_number(canvas, sheet, 555, 40, "Courier")

    turn = _next_page(canvas, sheet, finish)

    def row(text: str = "", bold: bool = False) -> None:
        nonlocal y
        if y < 60:
            y = turn()
        write(canvas, 50, y, text, "Courier-Bold" if bold else "Courier", 9.5)
        y -= 13

    row(fields.vendor_name, bold=True)
    row(sheet.address)
    if extras.contact:
        row(extras.contact)
    row("=" * 88)
    facts = [(style.number_label, fields.invoice_number), ("Date", day(sheet))]
    if fields.po_number:
        facts.append((style.order_label, fields.po_number))
    others = list(extras.references)
    for label, value in facts:
        left = f"{label.upper():<16}{value}"
        beside = others.pop(0) if others else None
        row(f"{left:<46}{beside[0].upper():<18}{beside[1]}" if beside else left)
    for label, value in others:
        row(f"{'':<46}{label.upper():<18}{value}")
    row(f"{'SOLD TO':<16}{BUYER[0]}")
    row(f"{'':<16}{BUYER[1]}")
    if extras.ship_to:
        row(f"{'SHIP TO':<16}{extras.ship_to[0]}")
        row(f"{'':<16}{extras.ship_to[1]}")
    row()
    code_width = 10 if extras.codes else 0
    room = 48 - code_width
    codes = "ITEM".ljust(code_width) if code_width else ""
    heading = style.item_label.upper().ljust(room)
    row(f"{'QTY':>7} {'UOM':<6}{codes}{heading}{'PRICE':>11}{'EXTENDED':>14}", True)
    row("-" * 88)
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        if i in extras.sections:
            row(f"{'':<14}** {extras.sections[i]} **")
        amounts = f"{price(line.unit_price, ''):>11}{money(line.amount, ''):>14}"
        code = extras.codes[i].ljust(code_width) if code_width else ""
        count = f"{quantity(line.quantity):>7} {unit.upper():<6}{code}"
        *more, last = wrap(line.description, room)
        for text in more:
            row(f"{count}{text}")
            count = " " * (14 + code_width)
        row(f"{count}{last:<{room}}{amounts}")
    row("-" * 88)
    for label, value in charges(sheet, ""):
        row(f"{label.upper():>72}{value:>14}")
    row(f"{style.total_label.upper():>72}{money(fields.total, sheet.symbol):>14}", bold=True)
    row(sheet.currency_note)
    row(f"PAY TO ACCOUNT  {fields.bank_account or ''}")
    if extras.remit_to:
        row(f"CHECKS TO       {extras.remit_to}")
    row()
    write_wrapped(canvas, 50, y, style.note, 500, "Courier", 9)
    finish()


def sidebar(canvas: Canvas, sheet: Sheet) -> None:
    """A coloured strip on the left holds everything except the lines and totals."""
    canvas.setPageSize(letter)
    fields, style, extras = sheet.fields, sheet.style, sheet.extras
    accent = HexColor(style.accent)

    def strip() -> None:
        canvas.setFillColor(accent)
        canvas.rect(0, 0, 178, HEIGHT, stroke=0, fill=1)

    strip()
    y = write_wrapped(canvas, 20, 735, fields.vendor_name, 145, style.bold, 14, white) - 4
    y = write_wrapped(canvas, 20, y, sheet.address, 145, style.font, 8.5, white) - 26
    facts = [(style.number_label, fields.invoice_number), ("Issued", day(sheet))]
    if fields.po_number:
        facts.append((style.order_label, fields.po_number))
    facts += extras.references
    facts.append(("Billed to", f"{BUYER[0]}, {BUYER[1]}"))
    if extras.ship_to:
        facts.append(("Shipped to", ", ".join(extras.ship_to)))
    facts.append(("Bank account", fields.bank_account or ""))
    size, gap = (8.5, 6) if extras.references else (10, 14)
    for label, value in facts:
        write(canvas, 20, y, label.upper(), style.font, 7, white)
        y = write_wrapped(canvas, 20, y - 13, value, 145, style.bold, size, white) - gap

    codes, ordered = ["Code"] * bool(extras.codes), ["Ordered"] * bool(extras.ordered)
    rows = [[*codes, style.item_label, *ordered, "Quantity", "Rate", "Amount"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                *extras.codes[i : i + 1],
                line.description,
                *map(quantity, extras.ordered[i : i + 1]),
                f"{quantity(line.quantity)} {unit}",
                price(line.unit_price, sheet.symbol),
                money(line.amount, sheet.symbol),
            ]
        )
    look: list[Any] = [
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, accent),
        ("LINEBELOW", (0, 1), (-1, -1), 0.3, HexColor("#cccccc")),
        ("ALIGN", (len(codes) + 1, 0), (-1, -1), "RIGHT"),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)

    def finish() -> None:
        page_number(canvas, sheet, 580, 40, style.font)

    def turn() -> float:
        finish()
        canvas.showPage()
        canvas.setPageSize(letter)
        strip()
        text = f"{style.number_label} {fields.invoice_number}, continued"
        write(canvas, 200, 728, text, style.bold, 11, accent)
        return 705

    write(canvas, 200, 728, "Invoice", style.bold, 22, accent)
    text_width = 190.0 - 54 * len(codes) - 44 * len(ordered)
    widths = [54.0] * len(codes) + [text_width] + [44.0] * len(ordered) + [65.0, 60, 75]
    floor = FORM_FLOOR if extras.references else FLOOR
    y = table(canvas, 196, 700, rows, widths, look, style.font, 9, len(codes), floor, turn) - 22
    if y < FLOOR + 14 * 4:
        y = turn() - 22
    for label, value in charges(sheet, sheet.symbol):
        write(canvas, 490, y, label, style.font, 9, GREY, "right")
        write(canvas, 580, y, value, style.font, 9, align="right")
        y -= 14
    write(canvas, 490, y - 6, style.total_label, style.bold, 12, accent, "right")
    write(canvas, 580, y - 6, money(fields.total, sheet.symbol), style.bold, 12, accent, "right")
    write(canvas, 200, 84, extras.contact, style.font, 8, GREY)
    write(canvas, 200, 72, sheet.currency_note, style.font, 8, GREY)
    write_wrapped(canvas, 200, 60, style.note, 370, style.font, 8, GREY)
    finish()


def compact(canvas: Canvas, sheet: Sheet) -> None:
    """Two boxes on top, a striped table, and totals as the table's last rows."""
    canvas.setPageSize(letter)
    fields, style, extras = sheet.fields, sheet.style, sheet.extras
    accent = HexColor(style.accent)
    facts = [(style.number_label, fields.invoice_number), ("Invoice date", day(sheet))]
    if fields.po_number:
        facts.append((style.order_label, fields.po_number))
    facts[1:1] = extras.references[:1]  # another number sits right under the invoice number
    facts += extras.references[1:]
    facts.append(("Remit to account", fields.bank_account or ""))
    step = 12 if extras.references else 17
    height = 116 if extras.references else 90
    canvas.setStrokeColor(accent)
    canvas.rect(48, 740 - height, 250, height)
    canvas.rect(314, 740 - height, 250, height)
    write(canvas, 58, 722, fields.vendor_name, style.bold, 12)
    write(canvas, 58, 708, sheet.address, style.font, 7.5)
    if extras.ship_to:
        write(canvas, 58, 697, extras.contact, style.font, 7.5)
        write(canvas, 58, 680, f"Sold to: {BUYER[0]}", style.font, 8)
        write(canvas, 58, 670, BUYER[1], style.font, 7.5)
        write(canvas, 58, 656, f"Ship to: {extras.ship_to[0]}", style.font, 8)
        write_wrapped(canvas, 58, 646, extras.ship_to[1], 232, style.font, 7.5)
    else:
        write(canvas, 58, 688, f"Ship to: {BUYER[0]}", style.font, 8)
        write(canvas, 58, 676, BUYER[1], style.font, 8)
    for i, (label, value) in enumerate(facts):
        write(canvas, 324, 722 - step * i, f"{label}:", style.font, 9)
        write(canvas, 430, 722 - step * i, value, style.bold, 9)

    codes = ["Item"] * bool(extras.codes)
    rows = [["#", *codes, style.item_label, "Qty", "UOM", "Each", "Line total"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                str(i + 1),
                *extras.codes[i : i + 1],
                line.description,
                quantity(line.quantity),
                unit,
                price(line.unit_price, sheet.symbol),
                money(line.amount, sheet.symbol),
            ]
        )
    text_column = 1 + len(codes)
    look: list[Any] = [
        ("FONT", (0, 0), (-1, 0), style.bold, 9),
        ("ALIGN", (text_column + 1, 0), (text_column + 1, -1), "RIGHT"),
        ("ALIGN", (text_column + 3, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    count = len(rows)
    blank = [""] * (text_column + 3)
    rows += [[*blank, label, value] for label, value in charges(sheet, sheet.symbol)]
    rows.append([*blank, style.total_label, money(fields.total, sheet.symbol)])
    stripes = [("BACKGROUND", (0, r), (-1, r), HexColor("#eef2f5")) for r in range(1, count, 2)]
    look = [
        *stripes,
        *look,
        ("LINEABOVE", (0, count), (-1, count), 0.8, accent),
        ("FONT", (text_column + 3, -1), (-1, -1), style.bold, 10),
    ]

    def finish() -> None:
        page_number(canvas, sheet, 564, 40, style.font)

    turn = _next_page(canvas, sheet, finish)
    widths = [22.0, *[58.0] * len(codes), 236.0 - 58 * len(codes), 44.0, 44.0, 90.0, 80.0]
    top, floor = 720.0 - height, FORM_FLOOR if extras.references else 100.0
    y = table(canvas, 48, top, rows, widths, look, style.font, 9, text_column, floor, turn)
    write(canvas, 48, y - 30, style.note, style.font, 8, GREY)
    write(canvas, 48, 54, sheet.currency_note, style.font, 8, GREY)
    finish()


LAYOUTS: list[Layout] = [classic, typewriter, sidebar, compact]
