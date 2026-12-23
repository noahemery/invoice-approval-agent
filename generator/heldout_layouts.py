"""Six invoice designs for the held-out set. None appears in the practice or training sets.

This file is held out too. Don't open it while working on the reader, matcher or prompts.
"""

from typing import Any

from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import landscape as sideways
from reportlab.lib.pagesizes import letter as letter_size
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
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

CURRENCY_NAMES = {"USD": "US dollars (USD)", "CAD": "Canadian dollars (CAD)", "EUR": "euros (EUR)"}


def _facts(canvas: Canvas, sheet: Sheet, x: float, y: float, step: float, each: int) -> float:
    """The vendor's other numbers and dates, as small captions in rows. Returns the next y."""
    font = sheet.style.font
    for i, (label, value) in enumerate(sheet.extras.references):
        across, down = i % each, i // each
        write(canvas, x + step * across, y - 24 * down, label, font, 7, GREY)
        write(canvas, x + step * across, y - 24 * down - 11, value, font, 9)
    return y - 24 * -(-len(sheet.extras.references) // each)


def _continued(canvas: Canvas, sheet: Sheet, size: tuple[float, float], x: float) -> float:
    """Start another page that says which invoice it belongs to. Returns where to carry on."""
    page_number(canvas, sheet, size[0] - 40, 28, sheet.style.font)
    canvas.showPage()
    canvas.setPageSize(size)
    text = f"{sheet.fields.vendor_name}, {sheet.fields.invoice_number} (continued)"
    write(canvas, x, size[1] - 44, text, sheet.style.bold, 9)
    return size[1] - 60


def letter(canvas: Canvas, sheet: Sheet) -> None:
    """A written letter on page one. The lines are on a schedule on page two."""
    canvas.setPageSize(letter_size)
    fields, style, symbol = sheet.fields, sheet.style, sheet.symbol
    write(canvas, 306 - 230, 720, fields.vendor_name, style.bold, 16, HexColor(style.accent))
    write(canvas, 76, 704, sheet.address, style.font, 9, GREY)
    write(canvas, 76, 692, sheet.extras.contact, style.font, 8, GREY)
    write(canvas, 76, 660, day(sheet), style.font, 11)
    write(canvas, 76, 632, BUYER[0], style.font, 11)
    write(canvas, 76, 617, BUYER[1], style.font, 11)
    order = f" against your order {fields.po_number}" if fields.po_number else ""
    paragraphs = [
        "Dear accounts team,",
        f"Please find below our invoice {fields.invoice_number} for goods supplied{order}. "
        "The full list of items is on the next page.",
        f"The amount now payable is {money(fields.total, symbol)}. Kindly send it to our bank "
        f"account {fields.bank_account or ''}.",
        style.note,
        "Yours sincerely,",
        f"Accounts department, {fields.vendor_name}",
    ]
    y = 580.0
    for paragraph in paragraphs:
        y = write_wrapped(canvas, 76, y, paragraph, 460, style.font, 11) - 12
    y = _facts(canvas, sheet, 76, y - 20, 155, 3)
    if sheet.extras.ship_to:
        write(canvas, 76, y - 14, f"Delivered to {', '.join(sheet.extras.ship_to)}", style.font, 8)
        write(canvas, 76, y - 28, f"Cheques: {sheet.extras.remit_to}", style.font, 8)
    write(canvas, 76, 60, style.small_print, style.font, 7.5, GREY)
    page_number(canvas, sheet, 572, 28, style.font)
    canvas.showPage()

    canvas.setPageSize(letter_size)
    heading = f"Schedule to invoice {fields.invoice_number}"
    write(canvas, 76, 720, heading, style.bold, 13, HexColor(style.accent))
    codes = sheet.extras.codes
    rows = [["Goods supplied", *["Ref."] * bool(codes), "Number", "Price each", "Sum"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        count = f"{quantity(line.quantity)} {unit}"
        amounts = [price(line.unit_price, symbol), money(line.amount, symbol)]
        rows.append([line.description, *codes[i : i + 1], count, *amounts])
    look: list[Any] = [
        ("FONT", (0, 0), (-1, 0), style.bold, 10),
        ("LINEABOVE", (0, 1), (-1, 1), 0.6, black),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [240.0 - 60 * bool(codes), *[60.0] * bool(codes), 80, 75, 75]

    def turn() -> float:
        return _continued(canvas, sheet, letter_size, 76)

    y = table(canvas, 70, 695, rows, widths, look, style.font, 10, 0, 90, turn) - 24
    if y < 130:
        y = turn() - 16
    for label, value in [*charges(sheet, symbol), ("Amount payable", money(fields.total, symbol))]:
        write(canvas, 76, y, f"{label}: {value}", style.font, 11)
        y -= 16
    write(canvas, 76, y - 4, sheet.currency_note, style.font, 9)
    page_number(canvas, sheet, 572, 28, style.font)


def landscape(canvas: Canvas, sheet: Sheet) -> None:
    """A wide ledger page. The amount comes first, and the currency is named once."""
    canvas.setPageSize(sideways(letter_size))
    fields, style = sheet.fields, sheet.style
    accent = HexColor(style.accent)
    canvas.setFillColor(accent)
    canvas.rect(0, 560, 792, 52, stroke=0, fill=1)
    write(canvas, 36, 580, fields.vendor_name, style.bold, 18, white)
    write(canvas, 756, 580, "TAX INVOICE", style.bold, 13, white, "right")
    write(canvas, 36, 543, sheet.address, style.font, 8.5, GREY)
    facts = [("Document", fields.invoice_number), ("Dated", day(sheet))]
    if fields.po_number:
        facts.append(("Customer order", fields.po_number))
    facts += [("Customer", BUYER[0]), ("Credit account", fields.bank_account or "")]
    x = 36.0
    for label, value in facts:
        write(canvas, x, 515, label, style.font, 8, GREY)
        write(canvas, x, 501, value, style.bold, 10)
        x += 190 if label == "Customer" else 135
    top = 475.0
    if sheet.extras.ship_to:
        top = _facts(canvas, sheet, 36, 482, 120, 6) - 4
        write(canvas, 756, 543, sheet.extras.contact, style.font, 8, GREY, "right")
    codes, asked = sheet.extras.codes, sheet.extras.ordered
    heads = [*["Stock ref."] * bool(codes), "Unit", "Unit cost", *["Ordered"] * bool(asked)]
    rows = [["Amount", "Item supplied", *heads, "Supplied" if asked else "Quantity"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        cost, count = price(line.unit_price, ""), quantity(line.quantity)
        wanted = map(quantity, asked[i : i + 1])
        amount = money(line.amount, "")
        rows.append([amount, line.description, *codes[i : i + 1], unit, cost, *wanted, count])
    look: list[Any] = [
        ("BOX", (0, 0), (-1, -1), 1, accent),
        ("LINEAFTER", (0, 0), (-2, -1), 0.4, accent),
        ("LINEBELOW", (0, 0), (-1, 0), 1, accent),
        ("ALIGN", (0, 0), (0, -1), "RIGHT"),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    room = 390.0 - 70 * bool(codes) - 60 * bool(asked)
    widths = [90.0, room, *[70.0] * bool(codes), 70.0, 90.0, *[60.0] * bool(asked), 80.0]

    def turn() -> float:
        return _continued(canvas, sheet, sideways(letter_size), 36)

    y = table(canvas, 36, top, rows, widths, look, style.font, 9.5, 1, 84, turn) - 22
    if y < 140:
        y = turn() - 16
    for label, value in [*charges(sheet, ""), ("Balance payable", money(fields.total, ""))]:
        write(canvas, 122, y, value, style.bold, 10, align="right")
        write(canvas, 134, y, label, style.font, 10)
        y -= 16
    named = CURRENCY_NAMES.get(fields.currency or "", fields.currency or "")
    write(canvas, 36, 60, f"All amounts are in {named}.", style.font, 9)
    write(canvas, 36, 44, style.note, style.font, 8, GREY)
    write(canvas, 36, 32, style.small_print, style.font, 7, GREY)
    page_number(canvas, sheet, 752, 28, style.font)


def cards(canvas: Canvas, sheet: Sheet) -> None:
    """No table at all. Each item is a card with the sum written out."""
    canvas.setPageSize(letter_size)
    fields, style, symbol = sheet.fields, sheet.style, sheet.symbol
    accent = HexColor(style.accent)
    canvas.setFillColor(accent)
    canvas.circle(306, 735, 16, stroke=0, fill=1)
    for height, text, font, size in [
        (700, fields.vendor_name, style.bold, 15),
        (686, sheet.address, style.font, 8.5),
        (660, f"Invoice {fields.invoice_number}  |  {day(sheet)}", style.font, 11),
    ]:
        canvas.setFont(font, size)
        canvas.setFillColor(black)
        canvas.drawCentredString(306, height, text)
    canvas.setFont(style.font, 10)
    reference = f"For {BUYER[0]}"
    if fields.po_number:
        reference += f"  |  Your reference {fields.po_number}"
    canvas.drawCentredString(306, 643, reference)
    y = 615.0
    if sheet.extras.ship_to:
        y = _facts(canvas, sheet, 104, 622, 82, 5) - 16
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        words = simpleSplit(line.description, style.bold, 10, 404)
        extra = 13 * (len(words) - 1)
        if y - extra < 110:
            y = _continued(canvas, sheet, letter_size, 104) - 12
        if i in sheet.extras.sections:
            write(canvas, 104, y, sheet.extras.sections[i], style.font, 8, GREY)
            y -= 16
        canvas.setFillColor(HexColor("#f4f4f0"))
        canvas.roundRect(90, y - 36 - extra, 432, 46 + extra, 6, stroke=0, fill=1)
        y = write_wrapped(canvas, 104, y - 6, line.description, 404, style.bold, 10) - 4.5
        sum_text = f"{quantity(line.quantity)} {unit} x {price(line.unit_price, symbol)}"
        for code in sheet.extras.codes[i : i + 1]:
            write(canvas, 280, y, f"No. {code}", style.font, 8, GREY)
        write(canvas, 104, y, sum_text, style.font, 9.5)
        write(canvas, 508, y, f"= {money(line.amount, symbol)}", style.bold, 10, align="right")
        y -= 30
    y -= 8
    if y < 170:
        y = _continued(canvas, sheet, letter_size, 104) - 20
    for label, value in charges(sheet, symbol):
        write(canvas, 104, y, label, style.font, 10)
        write(canvas, 508, y, value, style.font, 10, align="right")
        y -= 16
    write(canvas, 104, y - 8, "To pay", style.bold, 16, accent)
    write(canvas, 508, y - 8, money(fields.total, symbol), style.bold, 16, accent, "right")
    account = f"Bank transfer to account {fields.bank_account or ''}"
    write(canvas, 104, y - 34, account, style.font, 10)
    write(canvas, 104, y - 50, style.note, style.font, 8, GREY)
    write(canvas, 104, y - 62, sheet.extras.contact, style.font, 8, GREY)
    write(canvas, 104, y - 74, sheet.currency_note, style.font, 8)
    page_number(canvas, sheet, 572, 28, style.font)


def till_roll(canvas: Canvas, sheet: Sheet) -> None:
    """A long narrow receipt, 80 mm wide."""
    fields, style, symbol = sheet.fields, sheet.style, sheet.symbol
    text = "".join(line.description for line in fields.lines)
    height = 330.0 + 40 * len(fields.lines) + 10 * (len(text) // 40)
    height += 11 * (len(sheet.extras.references) + 5 + len(sheet.extras.sections))
    canvas.setPageSize((240, height))
    y = height - 24.0

    def row(left: str, right: str = "", bold: bool = False) -> None:
        nonlocal y
        font = "Courier-Bold" if bold else "Courier"
        if right:
            write(canvas, 228, y, right, font, 7.5, align="right")
        y = write_wrapped(canvas, 12, y, left, 216 if not right else 140, font, 7.5)

    row(fields.vendor_name, bold=True)
    row(sheet.address)
    y -= 6
    row("INVOICE", fields.invoice_number, True)
    row("DATE", day(sheet))
    if fields.po_number:
        row("P.O.", fields.po_number)
    for label, value in sheet.extras.references:
        row(label.upper(), value)
    row("CUSTOMER")
    row(BUYER[0])
    for part in sheet.extras.ship_to or ():
        row(part)
    row("-" * 48)
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        if i in sheet.extras.sections:
            row(sheet.extras.sections[i])
        row(line.description)
        count = f"  {quantity(line.quantity)} {unit} @ {price(line.unit_price, symbol)}"
        row(count, money(line.amount, symbol))
    row("-" * 48)
    for label, value in charges(sheet, symbol):
        row(label, value)
    row("TOTAL", money(fields.total, symbol), True)
    row("-" * 48)
    row("PAY BY TRANSFER TO")
    row(fields.bank_account or "")
    if sheet.currency_note:
        row(sheet.currency_note)
    y -= 6
    row(style.note)


def total_first(canvas: Canvas, sheet: Sheet) -> None:
    """The total sits in a band at the top, and the lines come last."""
    canvas.setPageSize(letter_size)
    fields, style, symbol = sheet.fields, sheet.style, sheet.symbol
    accent = HexColor(style.accent)
    write(canvas, 48, 738, fields.vendor_name, style.bold, 13)
    write(canvas, 564, 738, sheet.address, style.font, 8, GREY, "right")
    canvas.setFillColor(accent)
    canvas.rect(48, 652, 516, 66, stroke=0, fill=1)
    write(canvas, 64, 698, "Amount owed", style.font, 9, white)
    write(canvas, 64, 668, money(fields.total, symbol), style.bold, 24, white)
    write(canvas, 548, 698, "Pay to account", style.font, 9, white, "right")
    write(canvas, 548, 674, fields.bank_account or "", style.bold, 14, white, "right")
    write(canvas, 48, 628, "Invoice ref", style.font, 8, GREY)
    write(canvas, 48, 615, fields.invoice_number, style.bold, 10)
    write(canvas, 180, 628, "Raised on", style.font, 8, GREY)
    write(canvas, 180, 615, day(sheet), style.bold, 10)
    if fields.po_number:
        write(canvas, 310, 628, "Your ref", style.font, 8, GREY)
        write(canvas, 310, 615, fields.po_number, style.bold, 10)
    write(canvas, 430, 628, "Customer", style.font, 8, GREY)
    write_wrapped(canvas, 430, 615, BUYER[0], 134, style.bold, 9)
    if sheet.extras.ship_to:
        _facts(canvas, sheet, 270, 575, 105, 3)
        write(canvas, 48, 726, sheet.extras.contact, style.font, 8, GREY)
    write(canvas, 48, 575, "How this was worked out", style.bold, 11, accent)
    y = 555.0
    for label, value in charges(sheet, symbol):
        write(canvas, 48, y, label, style.font, 9.5)
        write(canvas, 240, y, value, style.font, 9.5, align="right")
        y -= 15
    codes = sheet.extras.codes
    rows = [["Qty", "Unit", "Rate", "Particulars", *["Part"] * bool(codes), "Value"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rate, value = price(line.unit_price, symbol), money(line.amount, symbol)
        count = quantity(line.quantity)
        rows.append([count, unit, rate, line.description, *codes[i : i + 1], value])
    look: list[Any] = [
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, HexColor("#999999")),
        ("FONT", (0, 0), (-1, 0), style.bold, 9),
        ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [46.0, 50, 66, 274 - 60 * bool(codes), *[60.0] * bool(codes), 80]

    def turn() -> float:
        return _continued(canvas, sheet, letter_size, 48)

    table(canvas, 48, y - 18, rows, widths, look, style.font, 9, 3, 90, turn)
    write(canvas, 48, 72, sheet.currency_note, style.font, 8)
    write(canvas, 48, 60, style.note, style.font, 8, GREY)
    write(canvas, 48, 48, style.small_print, style.font, 7, GREY)
    page_number(canvas, sheet, 572, 28, style.font)


def numbered_form(canvas: Canvas, sheet: Sheet) -> None:
    """A form with numbered boxes, like a government or freight document."""
    canvas.setPageSize(letter_size)
    fields, style, symbol = sheet.fields, sheet.style, sheet.symbol

    def box(x: float, y: float, width: float, label: str, value: str) -> None:
        canvas.setStrokeColor(black)
        canvas.setLineWidth(0.7)
        canvas.rect(x, y, width, 38)
        write(canvas, x + 4, y + 28, label, style.font, 6.5)
        size = min(10, 10 * (width - 12) / max(stringWidth(value, style.font, 10), 1))
        write(canvas, x + 6, y + 10, value, style.font, size)

    write(canvas, 48, 745, "REQUEST FOR PAYMENT", style.bold, 13)
    box(48, 698, 300, "1. Supplier", fields.vendor_name)
    box(348, 698, 216, "2. Invoice reference", fields.invoice_number)
    box(48, 660, 300, "3. Supplier address", sheet.address)
    box(348, 660, 216, "4. Date of issue", day(sheet))
    box(48, 622, 300, "5. Customer", BUYER[0])
    box(348, 622, 216, "6. Customer order number", fields.po_number or "")
    top = 612.0
    if sheet.extras.ship_to:
        box(48, 584, 516, "6a. Place of delivery", ", ".join(sheet.extras.ship_to))
        others = sheet.extras.references
        for i, (label, value) in enumerate(others):
            wide = 516 / len(others)
            box(48 + wide * i, 546, wide, f"6{'bcdefgh'[i]}. {label}", value)
        top = 536
    codes, asked = sheet.extras.codes, sheet.extras.ordered
    heads = [*["7a. Code"] * bool(codes), *["Ordered"] * bool(asked)]
    rows = [["7. Description of goods", *heads]]
    rows[0] += ["8. Qty", "9. Unit", "10. Unit price", "11. Amount"]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        amounts = [price(line.unit_price, symbol), money(line.amount, symbol)]
        wanted = map(quantity, asked[i : i + 1])
        count = quantity(line.quantity)
        rows.append([line.description, *codes[i : i + 1], *wanted, count, unit, *amounts])
    look: list[Any] = [
        ("GRID", (0, 0), (-1, -1), 0.7, black),
        ("FONTSIZE", (0, 0), (-1, 0), 6.5),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    room = 276.0 - 60 * bool(codes) - 46 * bool(asked)
    widths = [room, *[60.0] * bool(codes), *[46.0] * bool(asked), 50, 50, 65, 75]

    def turn() -> float:
        return _continued(canvas, sheet, letter_size, 48)

    y = table(canvas, 48, top, rows, widths, look, style.font, 9, 0, 80, turn) - 48
    if y < 130:
        y = turn() - 48
    parts = [
        ("12. Goods total", fields.subtotal),
        ("13. Tax", fields.tax),
        ("14. Carriage", fields.shipping),
        ("15. Total to pay", fields.total),
    ]
    for i, (label, amount) in enumerate(parts):
        box(48 + 129 * i, y, 129, label, money(amount, symbol))
    box(48, y - 38, 516, "16. Payee bank account", fields.bank_account or "")
    write(canvas, 48, y - 56, style.note, style.font, 8, GREY)
    write(canvas, 48, y - 68, sheet.extras.contact, style.font, 8, GREY)
    write(canvas, 48, y - 80, sheet.currency_note, style.font, 8)
    page_number(canvas, sheet, 572, 28, style.font)


LAYOUTS: list[Layout] = [letter, landscape, cards, till_roll, total_first, numbered_form]
