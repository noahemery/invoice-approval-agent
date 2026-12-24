"""Six invoice designs for the development set. None is built from the parts in mixed_layouts.py."""

from typing import Any

from reportlab.lib.colors import HexColor, black
from reportlab.lib.pagesizes import letter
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

PALE = HexColor("#f1f1ec")


def payment_stub(canvas: Canvas, sheet: Sheet) -> None:
    """The bottom third is a slip to cut off and send back with the payment."""
    flow = Flow(canvas, sheet, margin=50)
    fields, extras = sheet.fields, sheet.extras
    flow.text(50, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 250))
    flow.text(50, flow.y - 13, sheet.address, size=8)
    flow.text(50, flow.y - 24, extras.contact, size=8)
    facts = [*flow.main_facts("Date of invoice"), *extras.references]
    grid = [("GRID", (0, 0), (-1, -1), 0.5, black), ("BACKGROUND", (0, 0), (0, -1), PALE)]
    y = table(canvas, 322, flow.y + 10, [[a, b] for a, b in facts], [105, 135], [*grid], size=8)
    flow.text(50, flow.y - 50, "Customer:", True)
    flow.text(110, flow.y - 50, BUYER[0])
    below = flow.wrapped(110, flow.y - 62, BUYER[1], 190)
    if extras.ship_to:
        flow.text(50, below - 6, "Goods to:", True)
        flow.text(110, below - 6, extras.ship_to[0])
        below = flow.wrapped(110, below - 18, extras.ship_to[1], 190)
    flow.y = min(y, below) - 16

    codes, ordered = ["Product ID"] * bool(extras.codes), ["Req."] * bool(extras.ordered)
    rows = [[*ordered, "Sent", "Pack", *codes, sheet.style.item_label, "Cost", "Extension"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                *map(quantity, extras.ordered[i : i + 1]),
                quantity(line.quantity),
                unit,
                *extras.codes[i : i + 1],
                line.description,
                price(line.unit_price, sheet.symbol),
                money(line.amount, sheet.symbol),
            ]
        )
    look: list[Any] = [
        ("BOX", (0, 0), (-1, -1), 1, black),
        ("LINEBELOW", (0, 0), (-1, 0), 1, black),
        ("LINEAFTER", (0, 0), (-2, -1), 0.5, black),
        ("ALIGN", (-2, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, sheet.style.bold)
    text = len(ordered) + 2 + len(codes)
    widths = [38.0] * len(ordered) + [40.0, 48] + [72.0] * len(codes)
    widths += [512 - sum(widths) - 148, 68, 80]
    font = sheet.style.font
    flow.y = table(canvas, 50, flow.y, rows, widths, look, font, 8.5, text, 290, flow.turn)
    flow.y -= 16
    for label, value in charges(sheet, sheet.symbol):
        flow.text(450, flow.y, label, align="right")
        flow.text(556, flow.y, value, align="right")
        flow.y -= 12

    canvas.setDash(3, 3)
    flow.rule(212, color=black)
    canvas.setDash()
    flow.text(50, 200, "Please cut here and return this part with your payment", size=7, color=GREY)
    flow.text(50, 176, "REMITTANCE SLIP", True, size=12)
    flow.text(50, 158, f"Payable to: {fields.vendor_name}", size=8.5)
    if extras.remit_to:
        flow.text(50, 146, extras.remit_to, size=8.5)
    flow.text(50, 122, f"Electronic payment to account {fields.bank_account or ''}", size=8.5)
    flow.text(50, 98, sheet.style.note, size=7.5, color=GREY)
    flow.text(50, 87, sheet.currency_note, size=7.5, color=GREY)
    flow.text(556, 176, f"Ref. {fields.invoice_number}", align="right")
    canvas.setStrokeColor(black)
    canvas.rect(356, 116, 206, 34)
    flow.text(364, 129, sheet.style.total_label, True, size=9)
    flow.text(554, 128, money(fields.total, sheet.symbol), True, size=13, align="right")
    flow.finish()


def two_line_items(canvas: Canvas, sheet: Sheet) -> None:
    """No table. Each item takes two lines: its name, then how many at what price."""
    flow = Flow(canvas, sheet, margin=64, size=9.5)
    fields, extras = sheet.fields, sheet.extras
    flow.text(64, flow.y, "invoice", size=26, color=flow.accent)
    flow.text(548, flow.y + 8, fields.vendor_name, True, size=11, align="right")
    flow.text(548, flow.y - 4, sheet.address, size=8, align="right")
    flow.text(548, flow.y - 15, extras.contact, size=8, align="right")
    flow.y -= 46
    for label, value in [*flow.main_facts("When"), *extras.references]:
        flow.text(64, flow.y, label.lower(), color=GREY)
        flow.text(200, flow.y, value)
        flow.y -= 13
    flow.text(64, flow.y, "for", color=GREY)
    flow.text(200, flow.y, f"{BUYER[0]}, {BUYER[1]}")
    flow.y -= 13
    if extras.ship_to:
        flow.text(64, flow.y, "sent to", color=GREY)
        flow.y = flow.wrapped(200, flow.y, ", ".join(extras.ship_to), 340)
    flow.y -= 16
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        flow.need(50)
        if i in extras.sections:
            flow.text(64, flow.y, extras.sections[i], size=8, color=flow.accent)
            flow.y -= 15
        flow.text(548, flow.y, money(line.amount, sheet.symbol), align="right")
        flow.y = flow.wrapped(64, flow.y, line.description, 420, True)
        count = f"{quantity(line.quantity)} {unit} at {price(line.unit_price, sheet.symbol)}"
        if extras.ordered:
            count += f"  ({quantity(extras.ordered[i])} ordered)"
        if extras.codes:
            count += f"  ref. {extras.codes[i]}"
        flow.text(64, flow.y, count, size=8.5, color=GREY)
        flow.y -= 20
    flow.need(130)
    flow.rule(flow.y + 8, 1)
    flow.y -= 8
    for label, value in charges(sheet, sheet.symbol):
        flow.text(64, flow.y, label.lower())
        flow.text(548, flow.y, value, align="right")
        flow.y -= 14
    flow.text(64, flow.y - 4, sheet.style.total_label.lower(), True, size=13)
    flow.text(548, flow.y - 4, money(fields.total, sheet.symbol), True, size=13, align="right")
    flow.y -= 30
    flow.text(64, flow.y, f"pay by bank transfer to {fields.bank_account or ''}")
    checks = f"or by check to {extras.remit_to}" if extras.remit_to else ""
    flow.text(64, flow.y - 13, checks)
    flow.foot(sheet.style.note, sheet.currency_note)
    flow.finish()


def right_panel(canvas: Canvas, sheet: Sheet) -> None:
    """The lines on the left. A shaded panel on the right has the total, then everything else."""
    flow = Flow(canvas, sheet, margin=40)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style

    def panel() -> None:
        canvas.setFillColor(PALE)
        canvas.rect(424, 0, 188, letter[1], stroke=0, fill=1)

    def finish() -> None:
        flow.text(
            400, 30, f"Sheet {canvas.getPageNumber()} of {sheet.pages}", size=8, align="right"
        )

    def turn() -> float:
        finish()
        canvas.showPage()
        panel()
        flow.text(40, 740, f"{fields.vendor_name} / {fields.invoice_number}", True, size=9)
        return 720

    panel()
    y = 735.0
    flow.text(438, y, style.total_label, size=9)
    flow.text(438, y - 22, money(fields.total, sheet.symbol), True, size=17, color=flow.accent)
    y -= 48
    for label, value in charges(sheet, sheet.symbol):
        flow.text(438, y, label, size=8)
        flow.text(598, y, value, size=8, align="right")
        y -= 12
    y -= 10
    facts = [*flow.main_facts("Raised on"), ("Transfer to", fields.bank_account or "")]
    for label, value in [*facts, *extras.references]:
        flow.text(438, y, label, size=7.5, color=GREY)
        flow.text(438, y - 11, value, True, size=9)
        y -= 27
    for label, who in (("Client", BUYER), ("Site", extras.ship_to)):
        if who:
            flow.text(438, y, label, size=7.5, color=GREY)
            flow.text(438, y - 11, who[0], True, size=9)
            y = flow.wrapped(438, y - 22, who[1], 160, size=8) - 6

    flow.text(40, 735, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 360, 17))
    flow.text(40, 720, sheet.address, size=8, color=GREY)
    flow.text(40, 709, extras.contact, size=8, color=GREY)
    rows = [[style.item_label, "No.", "Price", "Sum"]]
    for line, unit in zip(fields.lines, sheet.units, strict=True):
        count = f"{quantity(line.quantity)} {unit}"
        rows.append([line.description, count, price(line.unit_price, ""), money(line.amount, "")])
    look: list[Any] = [
        ("FONT", (0, 0), (-1, 0), style.bold, 8),
        ("LINEABOVE", (0, 1), (-1, -1), 0.4, HexColor("#999999")),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [196.0, 58, 52, 64]
    y = table(canvas, 34, 680, rows, widths, look, style.font, 8.5, 0, 100, turn)
    flow.text(40, 72, sheet.currency_note, size=8, color=GREY)
    checks = f"Checks: {extras.remit_to}" if extras.remit_to else ""
    flow.text(40, 60, checks, size=8, color=GREY)
    flow.wrapped(40, 48, style.note, 360, size=8, color=GREY)
    finish()


def dotted_lines(canvas: Canvas, sheet: Sheet) -> None:
    """Labels and amounts joined by rows of dots, like a printed menu."""
    flow = Flow(canvas, sheet, margin=80)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style

    def dots(label: str, value: str, bold: bool = False, size: float = 9) -> None:
        start = 80 + flow.width(label, bold, size) + 5
        end = 532 - flow.width(value, bold, size) - 5
        each = flow.width(" .", False, size)
        flow.text(80, flow.y, label, bold, size=size)
        flow.text(end, flow.y, " ." * max(0, int((end - start) / each)), size=size, align="right")
        flow.text(532, flow.y, value, bold, size=size, align="right")
        flow.y -= size + 5

    def middle(text: str, size: float, bold: bool = False) -> None:
        flow.text(306 - flow.width(text, bold, size) / 2, flow.y, text, bold, size=size)
        flow.y -= size + 5

    middle(fields.vendor_name, flow.fitting(fields.vendor_name, 450, 16), True)
    middle(sheet.address, 9)
    middle(extras.contact, 8)
    flow.y -= 14
    for label, value in [*extras.references[:2], *flow.main_facts("Invoice dated")]:
        dots(label, value)
    for label, value in extras.references[2:]:
        dots(label, value)
    flow.y -= 8
    flow.y = flow.wrapped(80, flow.y, f"Charged to {BUYER[0]}, {BUYER[1]}", 452)
    if extras.ship_to:
        flow.y = flow.wrapped(80, flow.y, f"Delivered to {', '.join(extras.ship_to)}", 452)
    flow.y -= 14
    middle(style.item_label.upper(), 9, True)
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        flow.need(44)
        if i in extras.sections:
            flow.text(80, flow.y, extras.sections[i], True, size=8)
            flow.y -= 14
        flow.y = flow.wrapped(80, flow.y, line.description, 440)
        code = f"{extras.codes[i]}, " if extras.codes else ""
        count = (
            f"   {code}{quantity(line.quantity)} {unit} x {price(line.unit_price, sheet.symbol)}"
        )
        dots(count, money(line.amount, sheet.symbol))
        flow.y -= 3
    flow.need(110)
    flow.y -= 10
    for label, value in charges(sheet, sheet.symbol):
        dots(label, value)
    dots(style.total_label, money(fields.total, sheet.symbol), True, 12)
    flow.y -= 8
    dots("Our bank account", fields.bank_account or "")
    if extras.remit_to:
        dots("Our address for checks", extras.remit_to)
    flow.foot(sheet.currency_note, style.note)
    flow.finish()


def facts_last(canvas: Canvas, sheet: Sheet) -> None:
    """Opens with the lines. Who, when and which invoice come at the end, under the total."""
    flow = Flow(canvas, sheet, margin=46)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    flow.text(46, flow.y, fields.vendor_name, True, size=flow.fitting(fields.vendor_name, 330, 13))
    flow.text(566, flow.y, "Statement of goods invoiced", size=9, align="right")
    flow.rule(flow.y - 8, 2)
    codes = ["Ref."] * bool(extras.codes)
    ordered = ["Of"] * bool(extras.ordered)
    rows = [[style.item_label, *codes, "Unit value", "Billed", *ordered, "", "Line value"]]
    for i, (line, unit) in enumerate(zip(fields.lines, sheet.units, strict=True)):
        rows.append(
            [
                line.description,
                *extras.codes[i : i + 1],
                price(line.unit_price, ""),
                quantity(line.quantity),
                *map(quantity, extras.ordered[i : i + 1]),
                unit,
                money(line.amount, sheet.symbol),
            ]
        )
    look: list[Any] = [
        ("TEXTCOLOR", (0, 0), (-1, 0), flow.accent),
        ("ALIGN", (1 + len(codes), 0), (-3, -1), "RIGHT"),
        ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (0, -1), 0),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [72.0] * len(codes) + [58.0, 42] + [40.0] * len(ordered) + [46.0, 78]
    widths.insert(0, 520 - sum(widths))
    y = table(canvas, 46, flow.y - 16, rows, widths, look, style.font, 9, 0, 90, flow.turn)
    flow.y = y - 8
    flow.need(230, floor=60)
    flow.rule(flow.y, 0.8)
    flow.y -= 16
    together = [*charges(sheet, sheet.symbol)]
    for i, (label, value) in enumerate(together):
        flow.text(46 + i * 125, flow.y, label, size=8, color=GREY)
        flow.text(46 + i * 125, flow.y - 13, value)
    flow.text(566, flow.y, style.total_label, True, align="right")
    flow.text(566, flow.y - 16, money(fields.total, sheet.symbol), True, size=14, align="right")
    flow.y -= 30
    flow.rule(flow.y, 0.8)
    flow.y -= 18
    y = flow.y
    facts = [*extras.references[:1], *flow.main_facts("Dated"), *extras.references[1:]]
    for label, value in [*facts, ("Credit account", fields.bank_account or "")]:
        flow.text(46, y, f"{label}: {value}", size=8.5)
        y -= 12
    side = flow.wrapped(
        306, flow.y, f"Seller: {fields.vendor_name}, {sheet.address}", 260, size=8.5
    )
    side = flow.wrapped(306, side, extras.contact, 260, size=8.5) - 4
    side = flow.wrapped(306, side, f"Buyer: {BUYER[0]}, {BUYER[1]}", 260, size=8.5) - 4
    if extras.ship_to:
        side = flow.wrapped(306, side, f"Dispatched to: {', '.join(extras.ship_to)}", 260, size=8.5)
    if extras.remit_to:
        flow.wrapped(306, side - 4, f"Checks: {extras.remit_to}", 260, size=8.5)
    flow.foot(sheet.currency_note, style.note, y=34)
    flow.finish()


def small_sheet(canvas: Canvas, sheet: Sheet) -> None:
    """Half a letter page, as from a small shop's printer. Long invoices take several."""
    flow = Flow(canvas, sheet, page=(396, 612), margin=26, size=8)
    fields, extras, style = sheet.fields, sheet.extras, sheet.style
    canvas.setFillColor(HexColor("#222222"))
    flow.y = 580
    size = flow.fitting(f"{fields.vendor_name}", 230, 12)
    flow.text(26, flow.y, fields.vendor_name, True, size=size)
    flow.text(370, flow.y, "INVOICE", True, size=12, align="right")
    flow.text(26, flow.y - 12, sheet.address, size=7)
    flow.text(26, flow.y - 21, extras.contact, size=7)
    flow.y -= 40
    facts = [*flow.main_facts("Dt."), *extras.references]
    for i, (label, value) in enumerate(facts):
        x = 26 + 118 * (i % 3)
        flow.text(x, flow.y, f"{label}:", size=6.5, color=GREY)
        flow.text(x, flow.y - 9, value, size=flow.fitting(value, 110, 8))
        if i % 3 == 2 or i == len(facts) - 1:
            flow.y -= 23
    flow.y = flow.wrapped(26, flow.y - 2, f"Buyer: {BUYER[0]}, {BUYER[1]}", 340, size=7)
    if extras.ship_to:
        flow.y = flow.wrapped(26, flow.y, f"Drop-off: {', '.join(extras.ship_to)}", 340, size=7)
    rows = [["Qty", style.item_label, "@", "Amt"]]
    for line, unit in zip(fields.lines, sheet.units, strict=True):
        count = f"{quantity(line.quantity)} {unit}"
        rows.append([count, line.description, price(line.unit_price, ""), money(line.amount, "")])
    look: list[Any] = [
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, black),
        ("LINEBELOW", (0, -1), (-1, -1), 0.8, black),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]
    rows, look = with_sections(rows, sheet, look, style.bold)
    widths = [54.0, 182, 50, 58]
    flow.y = table(canvas, 26, flow.y, rows, widths, look, style.font, 8, 1, 80, flow.turn)
    flow.need(80, floor=70)
    flow.y -= 14
    for label, value in charges(sheet, ""):
        flow.text(26, flow.y, label)
        flow.text(150, flow.y, value, align="right")
        flow.y -= 11
    flow.text(26, flow.y - 2, style.total_label.upper(), True, size=9)
    flow.text(180, flow.y - 2, money(fields.total, sheet.symbol), True, size=9, align="right")
    flow.text(370, flow.y - 2, f"Acct for transfer {fields.bank_account or ''}", align="right")
    checks = f"Checks to {extras.remit_to}" if extras.remit_to else ""
    flow.foot(sheet.currency_note, checks, style.note, y=40)
    flow.finish()


LAYOUTS: list[Layout] = [
    payment_stub,
    two_line_items,
    right_panel,
    dotted_lines,
    facts_last,
    small_sheet,
]
