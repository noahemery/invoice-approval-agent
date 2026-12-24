"""Eight invoice designs for the final test set, which is scored once per finished model.

Don't open this while working on a model, its prompts or its training data. See CLAUDE.md.
"""

from textwrap import wrap
from typing import Any

from reportlab.lib.colors import HexColor, black, white
from reportlab.pdfgen.canvas import Canvas

from generator.drawing import (
    BUYER,
    GREY,
    charges,
    money,
    price,
    quantity,
    table,
    with_sections,
    write,
)
from generator.flow import Flow
from generator.shapes import Layout, Sheet

LINE = HexColor("#8c8c8c")


def address_at_the_foot(canvas: Canvas, sheet: Sheet) -> None:
    """Initials for a logo on top. The seller's name and address are only in the page footer."""
    flow = Flow(canvas, sheet, margin=56)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style

    def finish() -> None:
        flow.rule(78, 1)
        flow.text(56, 65, fields.vendor_name, True, size=9)
        flow.text(56, 54, f"{sheet.address}  |  {extras.contact}", size=7.5)
        flow.text(56, 43, f"Bank transfers: {fields.bank_account or ''}", size=7.5)
        if extras.remit_to:
            flow.text(230, 43, f"Mail: {extras.remit_to}", size=7.5)
        flow.text(556, 43, f"{canvas.getPageNumber()}/{sheet.pages}", size=7.5, align="right")

    def turn() -> float:
        finish()
        canvas.showPage()
        flow.text(56, 742, f"Invoice {fields.invoice_number}", True)
        return 722

    canvas.setFillColor(flow.accent)
    canvas.circle(82, 722, 24, stroke=0, fill=1)
    letters = "".join(word[0] for word in fields.vendor_name.split() if word[0].isalpha())[:2]
    flow.text(82 - flow.width(letters, True, 18) / 2, 716, letters, True, size=18, color=white)
    y = 738.0
    facts = flow.main_facts("Invoice date")
    for label, value in [*facts, *extras.references]:
        flow.text(556, y, value, align="right", size=8.5)
        flow.text(430, y, label, color=GREY, align="right", size=8.5)
        y -= 12
    flow.text(56, 672, BUYER[0], True, size=10)
    left = flow.wrapped(56, 659, BUYER[1], 230)
    if extras.ship_to:
        flow.text(56, left - 4, f"Goods sent to {extras.ship_to[0]},", size=8, color=GREY)
        left = flow.wrapped(56, left - 15, extras.ship_to[1], 250, size=8, color=GREY)
    codes, ordered = ["Item code"] * bool(extras.codes), ["On order"] * bool(extras.ordered)
    rows = [[style.item_label, *codes, *ordered, "Quantity", "Price per unit", "Total"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                line.description,
                *extras.codes[i : i + 1],
                *map(quantity, extras.ordered[i : i + 1]),
                f"{quantity(line.quantity)} {unit}",
                price(line.unit_price, sheet.symbol),
                money(line.amount, sheet.symbol),
            ]
        )
    look: list[Any] = [
        ("LINEBELOW", (0, 0), (-1, 0), 1, flow.accent),
        ("ALIGN", (1 + len(codes), 0), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (0, -1), 0),
        ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [66.0] * len(codes) + [48.0] * len(ordered) + [62.0, 86, 74]
    widths.insert(0, 500 - sum(widths))
    top = min(y, left) - 18
    flow.y = table(canvas, 56, top, rows, widths, look, style.font, 9, 0, 110, turn) - 18
    if flow.y < 200:
        flow.y = turn()
    for label, value in charges(sheet, sheet.symbol):
        flow.text(556, flow.y, f"{label}  {value}", align="right")
        flow.y -= 13
    total = f"{style.total_label}  {money(fields.total, sheet.symbol)}"
    flow.text(556, flow.y - 4, total, True, size=12, align="right")
    flow.text(56, 100, sheet.currency_note, size=8, color=GREY)
    flow.text(56, 89, style.note, size=8, color=GREY)
    finish()


def headings_in_the_margin(canvas: Canvas, sheet: Sheet) -> None:
    """A narrow left column names each part of the page. Everything else hangs to its right."""
    flow = Flow(canvas, sheet, margin=50)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style

    def part(name: str) -> None:
        flow.rule(flow.y + 13, 0.5, LINE)
        flow.text(50, flow.y, name, True, size=9, color=flow.accent)

    part("Seller")
    flow.text(150, flow.y, fields.vendor_name)
    flow.text(150, flow.y - 12, sheet.address)
    flow.text(150, flow.y - 24, extras.contact)
    flow.y -= 52
    part("Invoice")
    for label, value in [*flow.main_facts("Date"), *extras.references]:
        flow.text(150, flow.y, label)
        flow.text(290, flow.y, value)
        flow.y -= 12
    flow.y -= 14
    part("Buyer")
    flow.text(150, flow.y, f"{BUYER[0]}, {BUYER[1]}")
    flow.y -= 26
    if extras.ship_to:
        part("Shipment")
        flow.y = flow.wrapped(150, flow.y, ", ".join(extras.ship_to), 400) - 14
    part("Items")
    columns = ["", "Unit", "Rate", "Amount"]
    rows = [[style.item_label, *columns]]
    for line, unit in zip(fields.lines, sheet.units, strict=True):
        amounts = [price(line.unit_price, sheet.symbol), money(line.amount, sheet.symbol)]
        rows.append([line.description, quantity(line.quantity), unit, *amounts])
    look: list[Any] = [
        ("TEXTCOLOR", (0, 0), (-1, 0), GREY),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (0, -1), 0),
        ("TOPPADDING", (0, 0), (-1, 0), 0),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [208.0, 34, 42, 58, 70]
    top = flow.y + 9
    font = style.font
    flow.y = table(canvas, 150, top, rows, widths, look, font, 9, 0, 80, flow.turn) - 20
    flow.need(120)
    part("Amounts")
    for label, value in charges(sheet, sheet.symbol):
        flow.text(150, flow.y, label)
        flow.text(556, flow.y, value, align="right")
        flow.y -= 12
    flow.text(150, flow.y, style.total_label, True)
    flow.text(556, flow.y, money(fields.total, sheet.symbol), True, align="right")
    flow.y -= 26
    part("Payment")
    flow.text(150, flow.y, f"Account {fields.bank_account or ''}")
    if extras.remit_to:
        flow.text(150, flow.y - 12, f"Checks to {extras.remit_to}")
    flow.foot(sheet.currency_note, style.note)
    flow.finish()


def labels_on_every_line(canvas: Canvas, sheet: Sheet) -> None:
    """Each item is its own small block that repeats the labels, as billing software exports."""
    flow = Flow(canvas, sheet, margin=58)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    flow.text(58, flow.y, f"Invoice from {fields.vendor_name}", True, size=11)
    flow.text(58, flow.y - 14, sheet.address, size=8.5, color=GREY)
    flow.text(58, flow.y - 25, extras.contact, size=8.5, color=GREY)
    flow.y -= 50
    facts = [*flow.main_facts("Invoice date"), *extras.references]
    facts += [("Invoice to", ", ".join(BUYER))]
    facts += [("Ship to", ", ".join(extras.ship_to))] if extras.ship_to else []
    for label, value in facts:
        flow.text(58, flow.y, f"{label}: {value}")
        flow.y -= 12.5
    flow.y -= 12
    count = len(fields.lines)
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        flow.need(56)
        if i in extras.sections:
            flow.text(58, flow.y, extras.sections[i], True)
            flow.y -= 16
        flow.text(58, flow.y, f"Line {i + 1} of {count}", size=8, color=GREY)
        flow.y = flow.wrapped(130, flow.y, line.description, 420, True)
        parts = [f"Quantity: {quantity(line.quantity)} {unit}"]
        if extras.ordered:
            parts.append(f"Ordered: {quantity(extras.ordered[i])}")
        parts.append(f"Unit price: {price(line.unit_price, sheet.symbol)}")
        parts.append(f"Line total: {money(line.amount, sheet.symbol)}")
        if extras.codes:
            parts.append(f"SKU: {extras.codes[i]}")
        flow.text(130, flow.y, "    ".join(parts), size=8)
        flow.y -= 20
    flow.need(130)
    flow.rule(flow.y + 6, 0.5, LINE)
    flow.y -= 10
    for label, value in charges(sheet, sheet.symbol):
        flow.text(58, flow.y, f"{label}: {value}")
        flow.y -= 12.5
    flow.text(58, flow.y - 2, f"{style.total_label}: {money(fields.total, sheet.symbol)}", True)
    flow.y -= 26
    flow.text(58, flow.y, f"Bank account for payment: {fields.bank_account or ''}")
    if extras.remit_to:
        flow.text(58, flow.y - 12.5, f"Address for checks: {extras.remit_to}")
    flow.foot(sheet.currency_note, style.note)
    flow.finish()


def bars_and_dashes(canvas: Canvas, sheet: Sheet) -> None:
    """A mainframe report: fixed-width text in boxes drawn with bars and dashes."""
    flow = Flow(canvas, sheet, margin=36)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    wide = 120  # letters across

    def row(text: str = "") -> None:
        if flow.y < 60:
            flow.y = flow.turn()
        flow.canvas.setFont("Courier", 7.5)
        flow.canvas.setFillColor(black)
        flow.canvas.drawString(36, flow.y, text)
        flow.y -= 11.5

    def boxed(text: str) -> None:
        row(f"| {text:<{wide - 4}} |")

    edge = "+" + "-" * (wide - 2) + "+"
    row(edge)
    boxed(f"{fields.vendor_name:<84}INVOICE")
    boxed(sheet.address)
    boxed(extras.contact)
    row(edge)
    cells = [*flow.main_facts("Inv date"), *extras.references]
    for i in range(0, len(cells), 2):
        pair = [f"{label[:18]:<19}{value:<27}" for label, value in cells[i : i + 2]]
        boxed(" ".join(pair))
    row(edge)
    boxed(f"BILL TO  {BUYER[0]}, {BUYER[1]}")
    if extras.ship_to:
        boxed(f"SHIP TO  {extras.ship_to[0]}")
        boxed(f"         {extras.ship_to[1]}")
    line_edge = "+" + "+".join("-" * n for n in (5, 69, 9, 9, 11, 10)) + "+"
    row(line_edge)
    names = f"|{'LN':>4} | {style.item_label.upper():<67} |{'QTY':>8} | {'UM':<7} |"
    row(f"{names}{'PRICE':>10} |{'AMOUNT':>9} |")
    row(line_edge)
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        *more, last = wrap(line.description, 67)
        for text in more:
            row(f"|{'':>4} | {text:<67} |{'':>8} | {'':<7} |{'':>10} |{'':>9} |")
        row(
            f"|{i + 1:>4} | {last:<67} |{quantity(line.quantity):>8} | {unit:<7} |"
            f"{price(line.unit_price, ''):>10} |{money(line.amount, ''):>9} |"
        )
    row(line_edge)
    for label, value in charges(sheet, ""):
        row(f"{label.upper():>104}{value:>14}")
    row(f"{style.total_label.upper():>104}{money(fields.total, sheet.symbol):>14}")
    row()
    row(f"DEPOSIT ACCOUNT: {fields.bank_account or ''}")
    if extras.remit_to:
        row(f"CHECKS: {extras.remit_to}")
    row(sheet.currency_note)
    row(style.note)
    flow.finish()


def details_under_the_name(canvas: Canvas, sheet: Sheet) -> None:
    """Quantity first. The item code sits under the name, in the same cell of the table."""
    flow = Flow(canvas, sheet, margin=44)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    canvas.setFillColor(HexColor("#eeeeee"))
    canvas.rect(0, 664, 612, 128, stroke=0, fill=1)
    flow.text(44, 756, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 300))
    flow.text(44, 742, sheet.address, size=8)
    flow.text(44, 731, extras.contact, size=8)
    flow.text(44, 706, "INVOICE FOR", size=7, color=GREY)
    flow.text(44, 695, BUYER[0], True)
    flow.text(44, 683, BUYER[1], size=8)
    y = 762.0
    for label, value in [*flow.main_facts("Billed on"), *extras.references]:
        flow.text(382, y, label, size=8, color=GREY)
        flow.text(480, y, value, size=8)
        y -= 11
    top = 646.0
    if extras.ship_to:
        flow.text(44, 646, f"Delivery: {', '.join(extras.ship_to)}", size=8)
        top = 630.0
    ordered = ["Ordered"] * bool(extras.ordered)
    rows = [["Qty", *ordered, "Unit", style.item_label, "Unit cost", "Amount"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                quantity(line.quantity),
                *map(quantity, extras.ordered[i : i + 1]),
                unit,
                line.description,
                price(line.unit_price, sheet.symbol),
                money(line.amount, sheet.symbol),
            ]
        )
        if extras.codes:
            blank = [""] * (1 + len(ordered))
            rows.append([*blank, "", f"Item code {extras.codes[i]}", "", ""])
    look: list[Any] = [
        ("FONT", (0, 0), (-1, 0), style.bold, 8.5),
        ("LINEBELOW", (0, 0), (-1, 0), 1.5, black),
        ("ALIGN", (-2, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    widths = [38.0, *[46.0] * len(ordered), 44.0]
    widths += [524 - sum(widths) - 140, 66, 74]
    text = 2 + len(ordered)
    flow.y = table(canvas, 44, top, rows, widths, look, style.font, 8.5, text, 90, flow.turn)
    flow.y -= 14
    flow.need(110)
    side = flow.y
    flow.text(44, side, "How to pay", True)
    flow.text(44, side - 13, f"Bank account {fields.bank_account or ''}")
    if extras.remit_to:
        flow.text(44, side - 26, f"Check by mail to {extras.remit_to}", size=8)
    for label, value in charges(sheet, sheet.symbol):
        flow.text(400, flow.y, label)
        flow.text(562, flow.y, value, align="right")
        flow.y -= 13
    canvas.setFillColor(black)
    canvas.rect(392, flow.y - 11, 176, 19, stroke=0, fill=1)
    flow.text(400, flow.y - 5, style.total_label, True, color=white)
    total = money(fields.total, sheet.symbol)
    flow.text(562, flow.y - 5, total, True, color=white, align="right")
    flow.foot(sheet.currency_note, style.note)
    flow.finish()


def half_page_across(canvas: Canvas, sheet: Sheet) -> None:
    """Half a letter page on its side. Long invoices take several."""
    flow = Flow(canvas, sheet, page=(612, 396), margin=30, size=8)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    flow.y = 366
    flow.text(30, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 250, 13))
    flow.text(30, flow.y - 11, sheet.address, size=7)
    flow.text(30, flow.y - 20, extras.contact, size=7)
    flow.text(30, flow.y - 36, f"To {BUYER[0]}, {BUYER[1]}", size=7.5)
    if extras.ship_to:
        flow.wrapped(30, flow.y - 47, f"Via {', '.join(extras.ship_to)}", 270, size=7.5)
    facts = [*flow.main_facts("Date"), *extras.references]
    for i, (label, value) in enumerate(facts):
        x, y = 322 + 134 * (i % 2), flow.y - 12 * (i // 2)
        write(canvas, x, y, label, "Helvetica", 6.5, GREY)
        flow.text(x + 120, y, value, size=flow.fitting(value, 58, 8), align="right")
    ordered = ["Ord."] * bool(extras.ordered)
    rows = [["No.", style.item_label, *ordered, "Shpd.", "U/M", "Price", "Amount"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                str(10 * (i + 1)),
                line.description,
                *map(quantity, extras.ordered[i : i + 1]),
                quantity(line.quantity),
                unit,
                price(line.unit_price, ""),
                money(line.amount, ""),
            ]
        )
    look: list[Any] = [
        ("LINEABOVE", (0, 0), (-1, 0), 0.6, black),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, black),
        ("ALIGN", (2, 0), (-4, -1), "RIGHT"),
        ("ALIGN", (-2, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [28.0, 0, *[40.0] * len(ordered), 40, 44, 60, 66]
    widths[1] = 552 - sum(widths)
    font = style.font
    flow.y = table(canvas, 30, 292, rows, widths, look, font, 8, 1, 92, flow.turn) - 13
    flow.need(12, floor=78)
    flow.rule(74, 0.6, black)
    together = [*charges(sheet, ""), (style.total_label, money(fields.total, sheet.symbol))]
    for i, (label, value) in enumerate(together):
        last = i == len(together) - 1
        x = 582 if last else 330 + 62 * i
        size = 9 if last else 8
        flow.text(x, 63, label, last, size=7, align="right")
        flow.text(x, 52, value, last, size=size, align="right")
    flow.text(30, 63, f"Pay into {fields.bank_account or ''}", size=8)
    if extras.remit_to:
        flow.text(30, 52, f"or mail {extras.remit_to}", size=7)
    flow.text(30, 38, f"{sheet.currency_note} {style.note}".strip(), size=7, color=GREY)
    flow.finish()


def totals_in_a_row(canvas: Canvas, sheet: Sheet) -> None:
    """Three boxes of facts side by side, and the sums in one ruled row across the page."""
    flow = Flow(canvas, sheet, margin=48)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    size = flow.fitting(fields.vendor_name, 500, 18)
    flow.text(564, flow.y, fields.vendor_name, True, size=size, align="right")
    flow.text(564, flow.y - 14, sheet.address, size=8.5, align="right")
    flow.text(564, flow.y - 25, extras.contact, size=8.5, align="right")
    top = flow.y - 48
    boxes = [
        ("INVOICE", [f"{a}: {b}" for a, b in flow.main_facts("Date")]),
        ("REFERENCE", [f"{a}: {b}" for a, b in extras.references]),
        ("CUSTOMER", [BUYER[0], *BUYER[1].split(", ", 1), *(extras.ship_to or [])[:1]]),
    ]
    deepest = top
    for i, (name, texts) in enumerate(boxes):
        x, y = 48 + 176 * i, top
        flow.text(x, y, name, True, size=8, color=flow.accent)
        for text in texts:
            y = flow.wrapped(x, y - 13, text, 164, size=8.5) + 11.5
        deepest = min(deepest, y)
        canvas.setStrokeColor(LINE)
        canvas.line(x, top + 11, x + 164, top + 11)
    codes = ["Item"] * bool(extras.codes)
    rows = [[*codes, "Price", "x Qty", "", "= Amount", style.item_label]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                *extras.codes[i : i + 1],
                price(line.unit_price, sheet.symbol),
                quantity(line.quantity),
                unit,
                money(line.amount, sheet.symbol),
                line.description,
            ]
        )
    at = len(codes)
    look: list[Any] = [
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE),
        ("ALIGN", (at, 0), (at + 1, -1), "RIGHT"),
        ("ALIGN", (at + 3, 0), (at + 3, -1), "RIGHT"),
        ("LEFTPADDING", (at + 4, 0), (at + 4, -1), 16),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [70.0] * at + [66.0, 42, 44, 76]
    widths.append(516 - sum(widths))
    font = style.font
    flow.y = table(canvas, 48, deepest - 20, rows, widths, look, font, 9, at + 4, 96, flow.turn)
    flow.y -= 26
    flow.need(90)
    sums = [*charges(sheet, sheet.symbol), (style.total_label, money(fields.total, sheet.symbol))]
    each = 516 / len(sums)
    canvas.setStrokeColor(black)
    canvas.rect(48, flow.y - 24, 516, 38)
    for i, (label, value) in enumerate(sums):
        last = i == len(sums) - 1
        flow.text(56 + i * each, flow.y, label, size=8)
        flow.text(56 + i * each, flow.y - 15, value, last, size=11 if last else 10)
    flow.y -= 44
    flow.text(48, flow.y, f"Remit electronically to {fields.bank_account or ''}")
    if extras.remit_to:
        flow.text(48, flow.y - 13, f"or by check, {extras.remit_to}")
    flow.foot(sheet.currency_note, style.note)
    flow.finish()


FRENCH = {
    "Subtotal": "Subtotal / Sous-total",
    "Sales tax": "Tax / Taxe",
    "Shipping": "Shipping / Livraison",
}


def two_languages(canvas: Canvas, sheet: Sheet) -> None:
    """English and French labels together, as suppliers near the Canadian border print them."""
    flow = Flow(canvas, sheet, margin=52)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    flow.text(52, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 300, 14))
    flow.text(560, flow.y, "INVOICE / FACTURE", True, size=13, align="right")
    flow.text(52, flow.y - 13, sheet.address, size=8.5)
    flow.text(52, flow.y - 24, extras.contact, size=8.5)
    flow.y -= 48
    number, when, *order = flow.main_facts("Date (invoice / facture)")
    facts = [(f"{number[0]} / N\u00b0 de facture", number[1]), when]
    facts += [(f"{label} / Commande", value) for label, value in order]
    left = flow.y
    for label, value in [*facts, *extras.references]:
        flow.text(52, left, label, size=8, color=GREY)
        flow.text(210, left, value, True, size=8.5)
        left -= 12
    side = flow.y
    for label, who in (
        ("Sold to / Vendu \u00e0", BUYER),
        ("Ship to / Livrer \u00e0", extras.ship_to),
    ):
        if who:
            flow.text(350, side, label, size=8, color=GREY)
            flow.text(350, side - 11, who[0], True, size=8.5)
            side = flow.wrapped(350, side - 22, who[1], 210, size=8.5) - 5
    codes = ["Code"] * bool(extras.codes)
    heads = ["Qty / Qt\u00e9", "Unit / Unit\u00e9", "Price / Prix", "Amount / Montant"]
    rows = [[*codes, style.item_label, *heads]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                *extras.codes[i : i + 1],
                line.description,
                quantity(line.quantity),
                unit,
                price(line.unit_price, ""),
                money(line.amount, ""),
            ]
        )
    at = len(codes)
    look: list[Any] = [
        ("FONT", (0, 0), (-1, 0), style.font, 7.5),
        ("BOX", (0, 0), (-1, -1), 0.6, LINE),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, LINE),
        ("ALIGN", (at + 1, 0), (at + 1, -1), "RIGHT"),
        ("ALIGN", (at + 3, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [66.0] * at + [0.0, 56, 70, 70, 88]
    widths[at] = 508 - sum(widths)
    font, top = style.font, min(left, side) - 10
    flow.y = table(canvas, 52, top, rows, widths, look, font, 8.5, at, 96, flow.turn) - 18
    flow.need(120)
    code = fields.currency or ""
    for label, value in charges(sheet, ""):
        flow.text(450, flow.y, FRENCH[label], align="right")
        flow.text(554, flow.y, value, align="right")
        flow.y -= 13
    flow.text(450, flow.y - 3, f"{style.total_label} ({code}) / \u00c0 payer", True, align="right")
    flow.text(554, flow.y - 3, money(fields.total, sheet.symbol), True, size=11, align="right")
    flow.y -= 26
    flow.text(52, flow.y, f"Bank account / Compte bancaire: {fields.bank_account or ''}")
    if extras.remit_to:
        flow.text(52, flow.y - 13, f"Checks / Ch\u00e8ques: {extras.remit_to}")
    flow.foot(sheet.currency_note, style.note)
    flow.finish()


LAYOUTS: list[Layout] = [
    address_at_the_foot,
    headings_in_the_margin,
    labels_on_every_line,
    bars_and_dashes,
    details_under_the_name,
    half_page_across,
    totals_in_a_row,
    two_languages,
]
