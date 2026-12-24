"""Six invoice designs for the second development set.

The first set's designs shaped the training pages, so these check whether that helped in general.
None is built from the parts in mixed_layouts.py.
"""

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
)
from generator.flow import Flow
from generator.shapes import Layout, Sheet

SAND = HexColor("#efe9dc")
LINE = HexColor("#777777")


def service_ticket(canvas: Canvas, sheet: Sheet) -> None:
    """A form with a title bar over each part. Each item is a pair of rows inside one box."""
    flow = Flow(canvas, sheet, margin=45)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style

    def bar(title: str, right: str = "") -> None:
        canvas.setFillColor(HexColor("#d9d9d9"))
        canvas.rect(45, flow.y - 4, 522, 14, stroke=0, fill=1)
        flow.text(50, flow.y, title, True, size=8.5)
        flow.text(562, flow.y, right, True, size=8.5, align="right")
        flow.y -= 18

    flow.text(45, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 500, 16))
    flow.text(45, flow.y - 14, f"{sheet.address}    {extras.contact}", size=8)
    flow.y -= 36
    bar("INVOICE DETAILS")
    facts = [*flow.main_facts("Date billed"), *extras.references]
    for i, (label, value) in enumerate(facts):
        x = 50 + 260 * (i % 2)
        flow.text(x, flow.y, f"{label}:", size=8.5)
        flow.text(x + 125, flow.y, value, True, size=8.5)
        if i % 2 or i == len(facts) - 1:
            flow.y -= 13
    flow.y -= 4
    bar("CUSTOMER AND SITE")
    flow.text(50, flow.y, f"{BUYER[0]}, {BUYER[1]}")
    flow.y -= 12
    if extras.ship_to:
        flow.text(50, flow.y, f"Site: {', '.join(extras.ship_to)}", size=8.5)
        flow.y -= 12
    flow.y -= 6
    bar(style.item_label.upper(), "CHARGE")
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        flow.need(38)
        if i in extras.sections:
            flow.text(50, flow.y, extras.sections[i], True, size=8)
            flow.y -= 14
        numbers = [f"{quantity(line.quantity)} {unit}", price(line.unit_price, sheet.symbol)]
        if extras.ordered:
            numbers.append(f"of {quantity(extras.ordered[i])} requested")
        if extras.codes:
            numbers.append(f"stock no. {extras.codes[i]}")
        for n, text in enumerate(numbers):
            flow.text(50 + (0, 75, 145, 250)[n], flow.y, text, size=8.5)
        flow.y -= 12
        flow.text(50, flow.y, line.description)
        flow.text(562, flow.y, money(line.amount, sheet.symbol), align="right")
        flow.rule(flow.y - 5, 0.3, LINE)
        flow.y -= 17
    flow.need(100)
    flow.y -= 4
    bar("TOTALS")
    for label, value in charges(sheet, sheet.symbol):
        flow.text(50, flow.y, label)
        flow.text(562, flow.y, value, align="right")
        flow.y -= 12
    flow.text(50, flow.y, style.total_label, True, size=10.5)
    flow.text(562, flow.y, money(fields.total, sheet.symbol), True, size=10.5, align="right")
    flow.y -= 24
    flow.text(50, flow.y, f"Direct deposit account: {fields.bank_account or ''}")
    checks = f"Checks by post: {extras.remit_to}" if extras.remit_to else ""
    flow.foot(sheet.currency_note, checks, style.note)
    flow.finish()


def margin_notes(canvas: Canvas, sheet: Sheet) -> None:
    """Facts in a slim column on the left, level with the items, with nothing drawn around them."""
    flow = Flow(canvas, sheet, margin=40)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    flow.text(190, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 380, 14))
    flow.text(190, flow.y - 13, sheet.address, size=8)
    flow.text(190, flow.y - 24, extras.contact, size=8)
    flow.text(40, flow.y, "INVOICE", size=15, color=flow.accent)
    top = flow.y - 54
    facts = [*extras.references[:1], *flow.main_facts("Dated"), *extras.references[1:]]
    facts.append(("Our account", fields.bank_account or ""))
    y = top
    for label, value in facts:
        flow.text(40, y, label, size=7, color=GREY)
        flow.text(40, y - 10, value, size=flow.fitting(value, 132, 9))
        y -= 25
    for label, who in (("Charged to", BUYER), ("Delivered to", extras.ship_to)):
        if who:
            flow.text(40, y, label, size=7, color=GREY)
            y = flow.wrapped(40, y - 10, f"{who[0]}, {who[1]}", 134, size=7.5) - 5
    rows = [["Qty", style.item_label, "Each", "Total"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        name = line.description
        if extras.codes:
            name += f"\nCatalogue ref. {extras.codes[i]}"
        amounts = [price(line.unit_price, sheet.symbol), money(line.amount, sheet.symbol)]
        rows.append([f"{quantity(line.quantity)} {unit}", name, *amounts])
    look: list[Any] = [
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, black),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (0, -1), 0),
        ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [60.0, 190, 62, 70]
    y = table(canvas, 190, top + 12, rows, widths, look, style.font, 8.5, 1, 100, flow.turn)
    flow.y = y - 18
    flow.need(80)
    for label, value in charges(sheet, sheet.symbol):
        flow.text(190, flow.y, label)
        flow.text(572, flow.y, value, align="right")
        flow.y -= 13
    flow.rule(flow.y + 9, 0.3, white)
    flow.text(190, flow.y - 4, style.total_label, True, size=11)
    flow.text(572, flow.y - 4, money(fields.total, sheet.symbol), True, size=11, align="right")
    checks = f"By check: {extras.remit_to}" if extras.remit_to else ""
    flow.foot(sheet.currency_note, checks, style.note)
    flow.finish()


def order_status(canvas: Canvas, sheet: Sheet) -> None:
    """Three quantities per item: what this invoice bills, what was ordered and what is to come."""
    flow = Flow(canvas, sheet, margin=42)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    canvas.setFillColor(SAND)
    canvas.rect(42, flow.y - 30, 528, 46, stroke=0, fill=1)
    flow.text(50, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 330, 13))
    flow.text(50, flow.y - 13, sheet.address, size=8)
    flow.text(50, flow.y - 24, extras.contact, size=8)
    flow.text(562, flow.y, f"{style.number_label} {fields.invoice_number}", True, align="right")
    flow.y -= 48
    facts = [*flow.main_facts("Invoice made")[1:], *extras.references]
    for start in range(0, len(facts), 4):
        for i, (label, value) in enumerate(facts[start : start + 4]):
            x = 42 + 134 * i
            flow.text(x, flow.y, value, True, size=flow.fitting(value, 126, 9))
            flow.text(x, flow.y - 9, label, size=7, color=GREY)
        flow.y -= 28
    left = flow.wrapped(42, flow.y, f"Buyer: {BUYER[0]}, {BUYER[1]}", 250, size=8.5)
    if extras.ship_to:
        side = flow.wrapped(310, flow.y, f"To dock: {', '.join(extras.ship_to)}", 255, size=8.5)
        left = min(left, side)
    ordered = bool(extras.ordered)
    heads = ["This inv."] + ["Order total", "Due later"] * ordered
    rows = [["Stock", style.item_label, *heads, "Pack", "List", "Net"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        counts = [quantity(line.quantity)]
        if ordered:
            later = extras.ordered[i] - line.quantity
            shown = quantity(later) if later * 10 % 1 == 0 else "part"
            counts += [quantity(extras.ordered[i]), shown]
        code = extras.codes[i] if extras.codes else str(i + 1)
        amounts = [price(line.unit_price, ""), money(line.amount, "")]
        rows.append([code, line.description, *counts, unit, *amounts])
    look: list[Any] = [
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("BACKGROUND", (0, 0), (-1, 0), SAND),
        ("ALIGN", (2, 0), (-4, -1), "RIGHT"),
        ("ALIGN", (-2, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [64.0, 0, 52, *[60.0, 54.0] * ordered, 44, 56, 62]
    widths[1] = 528 - sum(widths)
    font = style.font
    flow.y = table(canvas, 42, left - 8, rows, widths, look, font, 8, 1, 100, flow.turn) - 18
    flow.need(90)
    bank = [f"Wire: {fields.bank_account or ''}"]
    bank += [f"Checks: {extras.remit_to}"] if extras.remit_to else []
    for n, text in enumerate(bank):
        flow.text(42, flow.y - 13 * n, text, size=8.5)
    for label, value in [*charges(sheet, sheet.symbol)]:
        flow.text(460, flow.y, label, align="right")
        flow.text(564, flow.y, value, align="right")
        flow.y -= 13
    flow.text(460, flow.y - 2, style.total_label, True, size=10.5, align="right")
    total = money(fields.total, sheet.symbol)
    flow.text(564, flow.y - 2, total, True, size=10.5, align="right")
    flow.foot(sheet.currency_note, style.note)
    flow.finish()


def small_tables(canvas: Canvas, sheet: Sheet) -> None:
    """Facts in the middle of the page between the items and the sums, seller on the right."""
    flow = Flow(canvas, sheet, margin=60)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    flow.text(60, flow.y, BUYER[0], True)
    flow.text(60, flow.y - 12, BUYER[1], size=8.5)
    if extras.ship_to:
        flow.text(60, flow.y - 26, f"c/o {extras.ship_to[0]}", size=8.5)
        flow.text(60, flow.y - 37, extras.ship_to[1], size=8)
    size = flow.fitting(fields.vendor_name, 200, 13)
    flow.text(552, flow.y - 60, fields.vendor_name, True, size=size, align="right")
    flow.text(552, flow.y - 73, sheet.address, size=8, align="right")
    flow.text(552, flow.y - 84, extras.contact, size=8, align="right")
    flow.text(60, flow.y - 84, f"Invoice {fields.invoice_number}", True, size=14)
    rows = [[style.item_label, "Count", "Rate", "Charge"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        name = (
            f"{line.description}   (code {extras.codes[i]})" if extras.codes else line.description
        )
        rate = f"{price(line.unit_price, sheet.symbol)}/{unit}"
        rows.append([name, quantity(line.quantity), rate, money(line.amount, sheet.symbol)])
    look: list[Any] = [
        ("LINEABOVE", (0, 0), (-1, 0), 1.2, flow.accent),
        ("LINEBELOW", (0, -1), (-1, -1), 1.2, flow.accent),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [292.0, 44, 84, 72]
    top = flow.y - 106
    font = style.font
    flow.y = table(canvas, 60, top, rows, widths, look, font, 9, 0, 90, flow.turn) - 20
    facts = [*flow.main_facts("Invoice day")[1:], *extras.references]
    facts.append(("Deposit to", fields.bank_account or ""))
    flow.need(13 * len(facts) + 90)
    for label, value in facts:
        middle = 300
        flow.text(middle - 8, flow.y, label, size=8.5, color=GREY, align="right")
        flow.text(middle, flow.y, value, size=8.5)
        flow.y -= 12.5
    flow.y -= 8
    sums = [*charges(sheet, sheet.symbol)]
    flow.text(60, flow.y, "   +   ".join(f"{label} {value}" for label, value in sums))
    total = f"{style.total_label}   {money(fields.total, sheet.symbol)}"
    flow.text(552, flow.y - 18, total, True, size=12, align="right")
    checks = f"Post checks to {extras.remit_to}" if extras.remit_to else ""
    flow.foot(sheet.currency_note, checks, style.note)
    flow.finish()


def counter_receipt(canvas: Canvas, sheet: Sheet) -> None:
    """Three rows per item: a running number and code, the name, then the sum worked out."""
    flow = Flow(canvas, sheet, page=(420, 640), margin=36, size=8.5)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    flow.y = 600
    flow.text(36, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 340, 13))
    flow.text(36, flow.y - 12, sheet.address, size=7.5)
    flow.text(36, flow.y - 22, extras.contact, size=7.5)
    flow.y -= 40
    for label, value in [*flow.main_facts("Sale date"), *extras.references]:
        flow.text(36, flow.y, label.upper(), size=7)
        flow.text(160, flow.y, value)
        flow.y -= 11.5
    flow.y = flow.wrapped(36, flow.y - 3, f"Sold to {BUYER[0]}, {BUYER[1]}", 340, size=8)
    if extras.ship_to:
        flow.y = flow.wrapped(36, flow.y, f"Goods to {', '.join(extras.ship_to)}", 340, size=8)
    flow.rule(flow.y, 0.6, black)
    flow.y -= 15
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        flow.need(44, floor=70)
        if i in extras.sections:
            flow.text(36, flow.y, extras.sections[i], True, size=7.5)
            flow.y -= 13
        code = f"   PLU {extras.codes[i]}" if extras.codes else ""
        flow.text(36, flow.y, f"Item {i + 1}{code}", size=7, color=GREY)
        flow.text(36, flow.y - 11, line.description, True)
        worked = (
            f"{price(line.unit_price, sheet.symbol)} per {unit}, {quantity(line.quantity)} sold"
        )
        flow.text(48, flow.y - 22, worked)
        flow.text(384, flow.y - 22, money(line.amount, sheet.symbol), align="right")
        flow.y -= 37
    flow.need(90, floor=70)
    flow.rule(flow.y + 10, 0.6, black)
    flow.y -= 4
    for label, value in charges(sheet, sheet.symbol):
        flow.text(300, flow.y, label, align="right")
        flow.text(384, flow.y, value, align="right")
        flow.y -= 12
    flow.text(300, flow.y - 2, style.total_label, True, size=10, align="right")
    flow.text(384, flow.y - 2, money(fields.total, sheet.symbol), True, size=10, align="right")
    flow.y -= 20
    flow.text(36, flow.y, f"Bank transfer to no. {fields.bank_account or ''}")
    checks = f"Checks to {extras.remit_to}" if extras.remit_to else ""
    flow.foot(sheet.currency_note, checks, style.note)
    flow.finish()


def total_beside_items(canvas: Canvas, sheet: Sheet) -> None:
    """The items take the left two thirds. The sums and bank account stand to their right."""
    flow = Flow(canvas, sheet, margin=44)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    flow.text(306 - flow.width("INVOICE", False, 11) / 2, flow.y, "INVOICE", size=11)
    flow.y -= 22
    flow.text(44, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 240, 12))
    flow.text(44, flow.y - 12, sheet.address, size=7.5)
    flow.text(44, flow.y - 22, extras.contact, size=7.5)
    y = flow.y
    for label, value in [*flow.main_facts("Date"), *extras.references]:
        flow.text(455, y, label, size=8.5, color=GREY, align="right")
        flow.text(568, y, value, size=flow.fitting(value, 108, 8.5), align="right")
        y -= 12
    left = flow.wrapped(44, flow.y - 40, f"Customer: {', '.join(BUYER)}", 230, size=8.5)
    if extras.ship_to:
        left = flow.wrapped(44, left, f"Drop at: {', '.join(extras.ship_to)}", 230, size=8.5)
    flow.y = min(y, left) - 14
    top = flow.y
    canvas.setStrokeColor(flow.accent)
    sums = [*charges(sheet, sheet.symbol)]
    canvas.rect(424, top - 66 - 26 * len(sums), 144, 78 + 26 * len(sums))
    y = top
    for label, value in sums:
        flow.text(432, y, label, size=7.5, color=GREY)
        flow.text(560, y - 11, value, align="right")
        y -= 26
    flow.text(432, y, style.total_label, True, size=8)
    flow.text(560, y - 14, money(fields.total, sheet.symbol), True, size=13, align="right")
    flow.text(432, y - 34, "Pay to account", size=7.5, color=GREY)
    flow.text(560, y - 45, fields.bank_account or "", align="right")
    rows = [[style.item_label, "Unit", "Price", "Units", "Value"]]
    for line, unit in zip(fields.lines, sheet.units, strict=True):
        numbers = [
            unit,
            price(line.unit_price, ""),
            quantity(line.quantity),
            money(line.amount, ""),
        ]
        rows.append([line.description, *numbers])
    look: list[Any] = [
        ("LINEBELOW", (0, 0), (-1, -1), 0.3, LINE),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (0, -1), 0),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [168.0, 44, 48, 44, 60]
    flow.y = table(canvas, 44, top + 12, rows, widths, look, style.font, 8.5, 0, 90, flow.turn)
    checks = f"Checks: {extras.remit_to}" if extras.remit_to else ""
    flow.foot(sheet.currency_note, checks, style.note)
    flow.finish()


LAYOUTS: list[Layout] = [
    service_ticket,
    margin_notes,
    order_status,
    small_tables,
    counter_receipt,
    total_beside_items,
]
