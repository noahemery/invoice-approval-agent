"""Invoice designs for the training set, put together at random from parts.

Four fixed designs taught the small model those four designs. Here each vendor gets its own mix of
header, fact block, columns, totals and wording, so there is little to learn by heart.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import Decimal
from io import BytesIO
from random import Random
from typing import Any

from reportlab.lib.colors import HexColor, black, white
from reportlab.lib.pagesizes import A4, letter
from reportlab.pdfgen.canvas import Canvas

from generator.drawing import BUYER, GREY, money, price, quantity, table, with_sections
from generator.flow import Flow
from generator.shapes import Sheet

TITLES = ["INVOICE", "Invoice", "TAX INVOICE", "Sales Invoice", "Commercial Invoice", "BILL", ""]
HEADINGS = {
    "no": ["#", "Ln", "Line", "No."],
    "code": ["Item no.", "SKU", "Part no.", "Code", "Catalog no.", "Stock #", "Article"],
    "ordered": ["Ordered", "Qty ord.", "Order qty", "Qty ordered", "Wanted"],
    "back": ["Backordered", "B/O", "Back order", "To follow", "Still to ship"],
    "qty": ["Qty", "Quantity", "QTY", "Units", "Count", "Shipped", "Qty billed", "Pieces"],
    "unit": ["Unit", "UOM", "U/M", "Per", "Sold by", "Measure"],
    "price": ["Unit price", "Price", "Rate", "Price each", "Unit cost", "Each", "Net price"],
    "amount": ["Amount", "Total", "Line total", "Extended", "Ext. price", "Net amount", "Value"],
}
DATE_LABELS = [
    "Date",
    "Invoice date",
    "Date issued",
    "Issued",
    "Billing date",
    "Dated",
    "Inv. date",
]
SUBTOTALS = ["Subtotal", "Sub-total", "Net total", "Goods total", "Merchandise", "Total before tax"]
TAXES = ["Sales tax", "Tax", "State tax", "Tax amount", "Taxes"]
SHIPPING = ["Shipping", "Freight", "Delivery", "Shipping & handling", "Carriage", "Postage"]
BANKS = [
    *(
        "Bank account",
        "Bank account no.",
        "Pay to account",
        "Bank acct #",
        "Remit to acct.",
        "ACH account",
    ),
    *("Beneficiary account", "Deposit to account", "Wire to account"),
]
BILL_TO = ["Bill to", "Sold to", "Customer", "Invoice to", "Billed to", "To"]
SHIP_TO = ["Ship to", "Deliver to", "Shipped to", "Delivery address"]
PATTERNS = ["{symbol}{value}", "{symbol}{value}", "{symbol} {value}", "{code} {value}"]
PATTERNS += ["{value} {code}"]
# How a line that takes several rows says how many at what price.
COUNTS = [
    *("{qty} {unit} @ {price}", "{qty} x {price} per {unit}", "{price} x {qty} {unit}"),
    *("{qty} {unit}, {price} each", "{qty} @ {price} ({unit})", "Qty {qty} {unit}   Price {price}"),
    "{price} / {unit}   {qty} {unit}",
    *("{qty}        {unit}        {price}", "{unit}        {price}        {qty}"),
]
# Numbers printed with an item that aren't part of its name. {code} is the vendor's item code.
NOTES = [
    *("SKU {code}", "Part {code}", "Cat. {code}", "Our no. {code}", "Stock code {code}"),
    *("Mfr. no. {n}", "Lot {n}", "Serial {n}", "Drawing {n}", "Batch {n}", "Bin {n}", "Tag {n}"),
]
AFTER = ["{text}  [{note}]", "{text}  ({note})", "{text}  |  {note}", "{text}  -  {note}"]


@dataclass(frozen=True)
class Mixed:
    """One vendor's design. Calling it draws an invoice."""

    size: tuple[float, float]
    margin: float
    text_size: float
    header: str  # left, right, center or band
    title: str
    facts: str  # right, left, strip, pairs or inline
    facts_first: bool  # above the addresses, when they aren't side by side
    fact_order: int  # a seed, or 0 for the invoice's own facts first
    after_label: str
    capitals: bool  # labels in capital letters
    columns: tuple[str, ...]
    headings: tuple[tuple[str, str], ...]
    rules: str  # grid, lines, header, stripes, box or none
    in_table: str  # how money is written in the table
    in_total: str
    commas: bool
    unit_with: str  # "qty" or "price" when the unit has no column of its own
    totals: str  # right, left or rows
    zeros: bool  # show tax and shipping even when there are none
    charge_labels: tuple[str, str, str]
    date_label: str
    bank_label: str
    bank_place: str  # facts, beside, under or foot
    routing: str
    bill_to: str
    ship_to: str
    floor: float
    # The rest is empty on a plain design.
    note: str = ""  # a number to print with each item, see NOTES
    note_place: str = "{text}\n{note}"
    rows: tuple[tuple[str, ...], ...] = ()  # what each row of an item holds, instead of a table
    count: str = ""
    indent: float = 0
    between: str = ""  # line, gap or none, between items that take several rows
    side: str = ""  # left or right: the facts are in a column next to the items
    side_width: float = 0
    side_look: str = ""  # pale, dark, line or none
    side_stacked: bool = False  # labels above their values
    side_addresses: bool = False
    side_whole: bool = False  # from the top of the page to the bottom

    def __call__(self, canvas: Canvas, sheet: Sheet) -> None:
        _Page(canvas, sheet, self).draw()


def mix(rng: Random) -> Mixed:
    """A design nobody has seen before. There are millions of combinations.

    A third are plain: one row for each item, with the facts above. The others have at least one
    thing that makes a page harder to read.
    """
    look = _plain(rng)
    if rng.random() < 1 / 3:
        return look
    changes = [_with_notes, _with_rows, _with_side, _with_other_order]
    chosen = [change for change in changes if rng.random() < 0.4] or [rng.choice(changes)]
    for change in chosen:
        look = change(look, rng)
    return look


def _with_notes(look: Mixed, rng: Random) -> Mixed:
    """A lot, part or serial number under or after the name of each item."""
    place = rng.choice(["{text}\n{note}", "{text}\n{note}", rng.choice(AFTER)])
    return replace(look, note=rng.choice(NOTES), note_place=place)


def _with_rows(look: Mixed, rng: Random) -> Mixed:
    """Each item takes two to four rows instead of one."""
    rows = [["name"], ["count"]]
    if rng.random() < 0.3:
        rows.reverse()
    if rng.random() < 0.5:
        rows.insert(rng.randint(0, 2), ["note"])
    if rng.random() < 0.15:
        rows.append(["amount"])
    else:
        rng.choice([row for row in rows if row != ["note"]]).append("amount")
    return replace(
        look,
        rows=tuple(tuple(row) for row in rows),
        count=rng.choice(COUNTS),
        note=look.note or rng.choice(NOTES),
        indent=rng.choice([0, 0, 12, 24, 40]),
        between=rng.choice(["line", "gap", "none"]),
        totals=rng.choice(["right", "right", "left"]),
    )


def _with_side(look: Mixed, rng: Random) -> Mixed:
    """The invoice number, dates and the rest stand beside the items, not above them."""
    whole = rng.random() < 0.4
    return replace(
        look,
        margin=min(look.margin, 42),
        text_size=min(look.text_size, 8.5),
        header="center" if whole else look.header,
        side=rng.choice(["left", "right"]),
        side_width=rng.choice([140, 155, 170, 185]),
        side_look=rng.choice(["pale", "dark", "line", "none"]),
        side_stacked=rng.random() < 0.6,
        side_addresses=rng.random() < 0.5,
        side_whole=whole,
        columns=tuple(kind for kind in look.columns if kind not in ("no", "ordered", "back")),
        in_table="{value}",
        totals="right",
        bank_place="under" if look.bank_place == "beside" else look.bank_place,
    )


def _with_other_order(look: Mixed, rng: Random) -> Mixed:
    """What was ordered comes after what is billed, and what is still to come may follow."""
    if look.side:
        return look
    columns = [kind for kind in look.columns if kind != "ordered"]
    if rng.random() < 0.7:
        columns.insert(columns.index("qty") + 1, "ordered")
    else:  # further away
        columns.insert(rng.randint(columns.index("qty") + 1, len(columns)), "ordered")
    if rng.random() < 0.6:
        at = columns.index("ordered")
        columns.insert(rng.choice([at, at + 1, at + 1]), "back")
    return replace(look, columns=tuple(columns))


def _plain(rng: Random) -> Mixed:
    middle = ["qty", "unit", "price"]
    rng.shuffle(middle)
    unit_with = ""
    if rng.random() < 0.35:
        middle.remove("unit")
        unit_with = rng.choice(["qty", "qty", "price", "none"])
    middle.insert(rng.randint(0, len(middle)) if rng.random() < 0.5 else 0, "text")
    middle.insert(middle.index("text") + rng.choice([0, 0, 1]), "code")
    middle.insert(middle.index("qty"), "ordered")
    middle.insert(len(middle) if rng.random() < 0.93 else 0, "amount")
    if rng.random() < 0.3:
        middle.insert(0, "no")
    names = {kind: rng.choice(labels) for kind, labels in HEADINGS.items()}
    pattern = rng.choice(PATTERNS)
    return Mixed(
        size=rng.choice([letter, letter, letter, A4]),
        margin=rng.choice([36, 42, 48, 54, 60]),
        text_size=rng.choice([8, 8.5, 9, 9, 9.5]),
        header=rng.choice(["left", "left", "right", "center", "band"]),
        title=rng.choice(TITLES),
        facts=rng.choice(["right", "right", "left", "strip", "pairs", "inline"]),
        facts_first=rng.random() < 0.5,
        fact_order=rng.randint(1, 10_000) if rng.random() < 0.6 else 0,
        after_label=rng.choice(["", "", ":", ":"]),
        capitals=rng.random() < 0.25,
        columns=tuple(middle),
        headings=tuple(names.items()),
        rules=rng.choice(["grid", "lines", "header", "stripes", "box", "none"]),
        in_table=rng.choice(["{value}", "{value}", pattern]),
        in_total=pattern,
        commas=rng.random() < 0.85,
        unit_with=unit_with,
        totals=rng.choice(["right", "right", "right", "left", "rows"]),
        zeros=rng.random() < 0.35,
        charge_labels=(rng.choice(SUBTOTALS), rng.choice(TAXES), rng.choice(SHIPPING)),
        date_label=rng.choice(DATE_LABELS),
        bank_label=rng.choice(BANKS),
        bank_place=rng.choice(["facts", "beside", "under", "foot", "foot"]),
        routing=f"{rng.randint(10_000_000, 99_999_999):09d}" if rng.random() < 0.35 else "",
        bill_to=rng.choice(BILL_TO),
        ship_to=rng.choice(SHIP_TO),
        floor=rng.choice([100, 130, 180, 240]),
    )


class _Page(Flow):
    def __init__(self, canvas: Canvas, sheet: Sheet, look: Mixed) -> None:
        super().__init__(canvas, sheet, look.size, look.margin, look.text_size)
        self.look = look

    def label(self, text: str) -> str:
        return text.upper() if self.look.capitals else text

    def amount(self, value: Decimal, pattern: str, unit_price: bool = False) -> str:
        shown = price(value, "") if unit_price else money(value, "")
        shown = shown if self.look.commas else shown.replace(",", "")
        symbol = self.sheet.symbol.strip()
        if pattern != "{value}" and symbol != "$" and "{symbol}" in pattern:
            pattern = "{code} {value}"  # "EUR 12.00", because these fonts have no euro sign
        return pattern.format(value=shown, symbol=symbol, code=self.sheet.fields.currency or "")

    # The parts, from top to bottom

    def draw(self) -> None:
        if self.look.side_whole:
            self.side_column()
        self.heading()
        if self.look.side:
            if not self.look.side_addresses:
                self.addresses_across()
            if not self.look.side_whole:
                self.side_column()
        elif self.look.facts in ("right", "left"):
            self.facts_beside_addresses()
        elif self.look.facts_first:
            self.facts_across()
            self.addresses_across()
        else:
            self.addresses_across()
            self.facts_across()
        if self.look.rows:
            self.lines_in_rows()
        else:
            self.lines()
        self.ending()
        self.finish()

    def heading(self) -> None:
        look, sheet = self.look, self.sheet
        name, contact = sheet.fields.vendor_name, sheet.extras.contact
        middle, wide = (self.left + self.right) / 2, self.right - self.left
        if look.header == "band":
            self.canvas.setFillColor(self.accent)
            self.canvas.rect(0, look.size[1] - 84, look.size[0], 84, stroke=0, fill=1)
            size = self.fitting(name, wide - 175)
            self.text(self.left, self.y + 5, name, True, size=size, color=white)
            title = self.fitting(look.title, 160, 18)
            self.text(
                self.right, self.y + 4, look.title, True, size=title, color=white, align="right"
            )
            self.y = look.size[1] - 102
            self.text(self.left, self.y, f"{sheet.address}  |  {contact}", size=8, color=GREY)
        elif look.header == "center":
            for text, size, bold in (
                (name, self.fitting(name, wide), True),
                (sheet.address, 9, False),
                (contact, 8, False),
                (look.title, 11, True),
            ):
                self.text(middle - self.width(text, bold, size) / 2, self.y, text, bold, size=size)
                self.y -= size + 6
            self.y += 5
        else:
            aside = look.header == "right"
            x, title_x = (self.right - 290, self.left) if aside else (self.left, self.right)
            side = "left" if aside else "right"
            title = self.fitting(look.title, wide - 305, 20)
            color = self.accent if look.rules != "none" else HexColor("#000000")
            self.text(title_x, self.y - 4, look.title, True, size=title, color=color, align=side)
            self.text(x, self.y, name, True, size=self.fitting(name, 290), color=color)
            y = self.wrapped(x, self.y - 15, sheet.address, 270, size=8.5, color=GREY)
            self.y = self.wrapped(x, y, contact, 270, size=8.5, color=GREY) + 8
        self.y -= 26

    def facts(self) -> list[tuple[str, str]]:
        """Every number and date about the invoice, in this vendor's order."""
        fields, look = self.fields, self.look
        main = self.main_facts(look.date_label)
        if look.bank_place == "facts":
            main.append((look.bank_label, fields.bank_account or ""))
        whole = main + self.sheet.extras.references
        if look.fact_order:
            Random(look.fact_order).shuffle(whole)
        return [(self.label(label) + look.after_label, value) for label, value in whole]

    def address(self, x: float, y: float, label: str, who: tuple[str, str], width: float) -> float:
        self.text(x, y, self.label(label) + self.look.after_label, True, size=8, color=self.accent)
        y = self.wrapped(x, y - 12, who[0], width, True, size=9)
        return self.wrapped(x, y, who[1], width, size=9)

    def facts_beside_addresses(self) -> None:
        facts, extras = self.facts(), self.sheet.extras
        labels = max(self.width(label) for label, _ in facts) + 12
        x = self.left if self.look.facts == "left" else self.right - 235
        values, y = x + max(labels, 95), self.y
        for label, value in facts:
            self.text(x, y, label, size=self.size, color=GREY)
            self.text(values, y, value, True, size=self.size)
            y -= self.step
        x = self.right - 210 if self.look.facts == "left" else self.left
        beside = self.address(x, self.y, self.look.bill_to, BUYER, 200) - 6
        if extras.ship_to:
            beside = self.address(x, beside, self.look.ship_to, extras.ship_to, 200)
        self.y = min(y, beside) - 12

    def addresses_across(self) -> None:
        half = (self.right - self.left) / 2
        y = self.address(self.left, self.y, self.look.bill_to, BUYER, half - 20)
        if self.sheet.extras.ship_to:
            who = self.sheet.extras.ship_to
            y = min(y, self.address(self.left + half, self.y, self.look.ship_to, who, half - 10))
        self.y = y - 14

    def facts_across(self) -> None:
        facts, wide = self.facts(), self.right - self.left
        if self.look.facts == "strip":  # labels in one row, values under them
            for start in range(0, len(facts), 4):
                row = facts[start : start + 4]
                self.canvas.setStrokeColor(self.accent)
                self.canvas.line(self.left, self.y + 11, self.right, self.y + 11)
                for i, (label, value) in enumerate(row):
                    x = self.left + i * wide / 4
                    self.text(x, self.y, label, size=7.5, color=GREY)
                    size = self.fitting(value, wide / 4 - 8, self.size)
                    self.text(x, self.y - 12, value, True, size=size)
                self.y -= 32
        elif self.look.facts == "pairs":  # two columns of label and value
            for i, (label, value) in enumerate(facts):
                x = self.left + (i % 2) * wide / 2
                self.text(x, self.y, label, size=self.size, color=GREY)
                self.text(
                    x + 115, self.y, value, size=self.fitting(value, wide / 2 - 122, self.size)
                )
                if i % 2 or i == len(facts) - 1:
                    self.y -= self.step
        else:  # one after another, like a sentence
            x = self.left
            for label, value in facts:
                needed = self.width(f"{label} ") + self.width(value, True) + 18
                if x + needed > self.right:
                    x, self.y = self.left, self.y - self.step
                self.text(x, self.y, f"{label} ", size=self.size)
                self.text(x + self.width(f"{label} "), self.y, value, True, size=self.size)
                x += needed
            self.y -= self.step
        self.y -= 10

    def side_column(self) -> None:
        """Draw the facts in a column, and leave the rest of the width to everything else."""
        look, extras = self.look, self.sheet.extras
        at_left = look.side == "left"
        x = self.left if at_left else self.right - look.side_width
        width, top = look.side_width, self.y
        dark = look.side_look == "dark"
        ink, faint = (white, white) if dark else (black, GREY)
        parts = [("fact", label, value) for label, value in self.facts()]
        if look.side_addresses:
            parts.append(("address", self.label(look.bill_to), ", ".join(BUYER)))
            if extras.ship_to:
                parts.append(("address", self.label(look.ship_to), ", ".join(extras.ship_to)))

        def write_parts() -> float:
            y = top
            for kind, label, value in parts:
                if look.side_stacked or kind == "address":
                    self.text(x, y, label, size=7, color=faint)
                    y = self.wrapped(x, y - 11, value, width, True, size=8.5, color=ink) - 5
                else:
                    self.text(x, y, label, size=7.5, color=faint)
                    room = width - self.width(label, size=7.5) - 8
                    size = max(6.5, self.fitting(value, room, 8.5))
                    self.text(x + width, y, value, True, size=size, color=ink, align="right")
                    y -= 13
            return y

        self.canvas.saveState()
        bottom = 0.0 if look.side_whole else self.measured(write_parts)
        height = (look.size[1] if look.side_whole else top + 16) - bottom
        if look.side_look in ("pale", "dark"):
            self.canvas.setFillColor(self.accent if dark else HexColor("#eef0ea"))
            self.canvas.rect(x - 8, bottom, width + 16, height, stroke=0, fill=1)
        elif look.side_look == "line":
            self.canvas.setStrokeColor(self.accent)
            edge = x + width + 8 if at_left else x - 8
            self.canvas.line(edge, bottom, edge, bottom + height)
        self.canvas.restoreState()
        write_parts()
        if at_left:
            self.left += width + 20
        else:
            self.right -= width + 20

    def measured(self, draw: Callable[[], float]) -> float:
        """Where drawing something would end, without keeping what it draws."""
        canvas, self.canvas = self.canvas, Canvas(BytesIO())
        bottom = draw()
        self.canvas = canvas
        return bottom

    def notes(self) -> list[str]:
        """The number to print with each item, such as "Lot 48213"."""
        look, extras = self.look, self.sheet.extras
        if not look.note:
            return ["" for _ in self.fields.lines]
        rng = Random(self.fields.invoice_number)
        numbers = [str(rng.randint(1000, 999_999)) for _ in self.fields.lines]
        codes = extras.codes or numbers
        return [look.note.format(code=c, n=n) for c, n in zip(codes, numbers, strict=True)]

    def lines_in_rows(self) -> None:
        look, style = self.look, self.sheet.style
        self.totals_drawn = False
        self.rule(self.y - 5, 0.8)
        self.text(self.left, self.y, self.label(style.item_label), True)
        amount = self.label(dict(look.headings)["amount"])
        self.text(self.right, self.y, amount, True, align="right")
        self.y -= self.step + 6
        needed = (len(look.rows) + 1) * self.step + 14
        items = zip(self.fields.lines, self.sheet.units, self.notes(), strict=True)
        for i, (line, unit, note) in enumerate(items):
            self.need(needed)
            if i in self.sheet.extras.sections:
                self.text(self.left, self.y, self.sheet.extras.sections[i], True, size=8)
                self.y -= self.step + 2
            count = look.count.format(
                qty=quantity(line.quantity),
                unit=unit,
                price=self.amount(line.unit_price, look.in_table, unit_price=True),
            )
            says = {"name": line.description, "count": count, "note": note}
            total = self.amount(line.amount, look.in_table)
            for n, row in enumerate(look.rows):
                x = self.left + (look.indent if n else 0)
                top = self.y
                if row[0] != "amount":
                    room = self.right - x - (75 if "amount" in row else 0)
                    self.y = self.wrapped(x, top, says[row[0]], room, row[0] == "name" and n == 0)
                else:
                    self.y -= self.step
                if "amount" in row:
                    self.text(self.right, top, total, align="right")
            if look.between == "line":
                self.rule(self.y + self.size - 2, 0.3, HexColor("#bbbbbb"))
            self.y -= {"line": 7, "gap": 9, "none": 2}[look.between]

    def lines(self) -> None:
        look, sheet = self.look, self.sheet
        extras, style = sheet.extras, sheet.style
        billed = [line.quantity for line in sheet.fields.lines]
        back = [o - b for o, b in zip(extras.ordered, billed, strict=False)]
        missing = {
            "code": not extras.codes or "{code}" in look.note,
            "ordered": not extras.ordered,
            # 0.75 here would look like an amount of money that isn't in the answer.
            "back": not back or any(q * 10 % 1 for q in back),
        }
        columns = [kind for kind in look.columns if not missing.get(kind)]
        headings = dict(look.headings) | {"text": style.item_label}
        cells = [{kind: self.label(headings[kind]) for kind in columns}]
        items = zip(sheet.fields.lines, sheet.units, self.notes(), strict=True)
        for i, (line, unit, note) in enumerate(items):
            text = line.description
            each = {
                "no": str(i + 1),
                "code": "".join(extras.codes[i : i + 1]),
                "text": look.note_place.format(text=text, note=note) if note else text,
                "ordered": "".join(map(quantity, extras.ordered[i : i + 1])),
                "back": "".join(map(quantity, back[i : i + 1])),
                "qty": quantity(line.quantity) + (f" {unit}" if look.unit_with == "qty" else ""),
                "unit": unit,
                "price": self.amount(line.unit_price, look.in_table, unit_price=True)
                + (f" / {unit}" if look.unit_with == "price" else ""),
                "amount": self.amount(line.amount, look.in_table),
            }
            cells.append(each)
        wide = {kind: max(self.width(row[kind], True) for row in cells) + 14 for kind in columns}
        amounts = [self.width(value, True) for _, value in self.charges()]
        wide["amount"] = max(wide["amount"], max(amounts) + 14)
        for extra in ("no", "back", "code"):  # leave out what there is no room for
            room = self.right - self.left - sum(wide[k] for k in columns if k != "text")
            if room < 110 and extra in columns:
                columns.remove(extra)
        wide["text"] = self.right - self.left - sum(wide[k] for k in columns if k != "text")
        widths, text_at = [wide[kind] for kind in columns], columns.index("text")
        rows = [[row[kind] for kind in columns] for row in cells]
        if self.width(rows[0][text_at], True) > wide["text"] - 12:
            rows[0][text_at] = self.label("Item")
        rows, commands = with_sections(rows, sheet, self.rules(columns), style.bold)
        # The labels need the column before the amounts, which can't be the one that wraps.
        self.totals_drawn = (
            look.totals == "rows" and columns[-1] == "amount" and columns[-2] != "text"
        )
        if self.totals_drawn:
            count = len(rows)
            blank = [""] * (len(columns) - 2)
            for label, value in self.charges():
                rows.append([*blank, label, value])
            commands += [("ALIGN", (0, count), (-1, -1), "RIGHT")]
            commands += [("FONT", (0, -1), (-1, -1), style.bold, self.size)]
        self.y = table(
            self.canvas,
            self.left,
            self.y,
            rows,
            widths,
            commands,
            style.font,
            self.size,
            text_at,
            look.floor,
            self.turn,
        )

    def rules(self, columns: list[str]) -> list[Any]:
        grey = HexColor("#bbbbbb")
        bold = ("FONT", (0, 0), (-1, 0), self.sheet.style.bold, self.size)
        looks: dict[str, list[Any]] = {
            "grid": [
                ("GRID", (0, 0), (-1, -1), 0.5, grey),
                ("BACKGROUND", (0, 0), (-1, 0), self.accent),
                ("TEXTCOLOR", (0, 0), (-1, 0), white),
            ],
            "lines": [("LINEBELOW", (0, 0), (-1, -1), 0.4, grey)],
            "header": [
                ("LINEABOVE", (0, 0), (-1, 0), 1, self.accent),
                ("LINEBELOW", (0, 0), (-1, 0), 1, self.accent),
            ],
            "stripes": [("ROWBACKGROUNDS", (0, 1), (-1, -1), [white, HexColor("#eef2f5")])],
            "box": [
                ("BOX", (0, 0), (-1, -1), 0.8, self.accent),
                ("LINEAFTER", (0, 0), (-1, -1), 0.4, grey),
            ],
            "none": [],
        }
        numbers = {"ordered", "back", "qty", "price", "amount"}
        right = [i for i, kind in enumerate(columns) if kind in numbers]
        return [
            bold,
            *looks[self.look.rules],
            *(("ALIGN", (i, 0), (i, -1), "RIGHT") for i in right),
        ]

    def charges(self) -> list[tuple[str, str]]:
        fields, look = self.sheet.fields, self.look
        amounts = zip(
            look.charge_labels, (fields.subtotal, fields.tax, fields.shipping), strict=True
        )
        rows = [
            (self.label(label), self.amount(value, look.in_table))
            for i, (label, value) in enumerate(amounts)
            if value or i == 0 or look.zeros
        ]
        total = self.amount(fields.total, look.in_total)
        return [*rows, (self.label(self.sheet.style.total_label), total)]

    def ending(self) -> None:
        look, sheet = self.look, self.sheet
        if self.y < 190:
            self.y = self.turn()
        self.y -= 22
        bank = self.bank_lines()
        beside = self.y
        if look.bank_place == "beside" and look.totals != "left":
            for text in bank:
                self.text(self.left, beside, text, size=self.size)
                beside -= self.step
        if not self.totals_drawn:
            edge = self.left + 230 if look.totals == "left" else self.right
            for i, (label, value) in enumerate(rows := self.charges()):
                last = i == len(rows) - 1
                size = self.size + 2 if last else self.size
                self.text(edge - 105, self.y, label, last, size=size, align="right")
                self.text(edge - 4, self.y, value, last, size=size, align="right")
                self.y -= size + 5
        self.y = min(self.y, beside) - 12
        if look.bank_place == "under" or (look.bank_place == "beside" and look.totals == "left"):
            for text in bank:
                self.text(self.left, self.y, text, size=self.size)
                self.y -= self.step
        foot = [sheet.currency_note, sheet.style.small_print, sheet.style.note]
        if sheet.extras.remit_to:
            foot.append(f"Mail checks to {sheet.extras.remit_to}")
        if look.bank_place == "foot":
            foot += [", ".join(bank)]
        self.foot(*foot)

    def bank_lines(self) -> list[str]:
        account = f"{self.label(self.look.bank_label)}{self.look.after_label or ' '}"
        account += f" {self.sheet.fields.bank_account or ''}"
        routing = [f"Routing no. {self.look.routing}"] if self.look.routing else []
        return [*routing, account.replace("  ", " ")]
