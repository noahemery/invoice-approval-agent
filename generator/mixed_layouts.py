"""Invoice designs for the training set, put together at random from parts.

Four fixed designs taught the small model those four designs. Here each vendor gets its own mix of
header, fact block, columns, totals and wording, so there is little to learn by heart.
"""

from dataclasses import dataclass
from decimal import Decimal
from random import Random
from typing import Any

from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4, letter
from reportlab.pdfgen.canvas import Canvas

from generator.drawing import BUYER, GREY, money, price, quantity, table, with_sections
from generator.flow import Flow
from generator.shapes import Sheet

TITLES = ["INVOICE", "Invoice", "TAX INVOICE", "Sales Invoice", "Commercial Invoice", "BILL", ""]
HEADINGS = {
    "no": ["#", "Ln", "Line", "No."],
    "code": ["Item no.", "SKU", "Part no.", "Code", "Catalog no.", "Stock #", "Article"],
    "ordered": ["Ordered", "Qty ord.", "Order qty"],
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

    def __call__(self, canvas: Canvas, sheet: Sheet) -> None:
        _Page(canvas, sheet, self).draw()


def mix(rng: Random) -> Mixed:
    """A design nobody has seen before. There are millions of combinations."""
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
        self.heading()
        if self.look.facts in ("right", "left"):
            self.facts_beside_addresses()
        elif self.look.facts_first:
            self.facts_across()
            self.addresses_across()
        else:
            self.addresses_across()
            self.facts_across()
        self.lines()
        self.ending()
        self.finish()

    def heading(self) -> None:
        look, sheet = self.look, self.sheet
        name, contact = sheet.fields.vendor_name, sheet.extras.contact
        middle, wide = look.size[0] / 2, self.right - self.left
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

    def lines(self) -> None:
        look, sheet = self.look, self.sheet
        extras, style = sheet.extras, sheet.style
        missing = {"code": not extras.codes, "ordered": not extras.ordered}
        columns = [kind for kind in look.columns if not missing.get(kind)]
        headings = dict(look.headings) | {"text": style.item_label}
        rows = [[self.label(headings[kind]) for kind in columns]]
        for i, (line, unit) in enumerate(zip(sheet.fields.lines, sheet.units, strict=True)):
            each = {
                "no": str(i + 1),
                "code": "".join(extras.codes[i : i + 1]),
                "text": line.description,
                "ordered": "".join(map(quantity, extras.ordered[i : i + 1])),
                "qty": quantity(line.quantity) + (f" {unit}" if look.unit_with == "qty" else ""),
                "unit": unit,
                "price": self.amount(line.unit_price, look.in_table, unit_price=True)
                + (f" / {unit}" if look.unit_with == "price" else ""),
                "amount": self.amount(line.amount, look.in_table),
            }
            rows.append([each[kind] for kind in columns])
        text = columns.index("text")
        widths = [max(self.width(row[i], True) for row in rows) + 14 for i in range(len(columns))]
        amounts = [self.width(value, True) for _, value in self.charges()]
        widths[columns.index("amount")] = max(widths[columns.index("amount")], max(amounts) + 14)
        widths[text] = self.right - self.left - sum(widths) + widths[text]
        if self.width(rows[0][text], True) > widths[text] - 12:
            rows[0][text] = self.label("Item")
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
            text,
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
        numbers = {"ordered", "qty", "price", "amount"}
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
