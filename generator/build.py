"""Builds each case so that its right answer is known in advance.

A scenario starts from an order, a delivery and an invoice that agree, then
changes one thing on purpose. The answer is written down next to that change.
Nothing here runs the payment gate.

The faults are small, because an obvious one tests nothing: one box too many, a
size that wasn't ordered, two digits swapped in the total.
"""

import re
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from random import Random

from generator.shapes import Catalog, Extras, Item, Seller, Sheet
from invoice_agent.cases import Case, PastPayment, Receipt, Records
from invoice_agent.models import (
    Decision,
    InvoiceFields,
    InvoiceLine,
    POLine,
    POStatus,
    PurchaseOrder,
    Reason,
    Vendor,
)

# The policy numbers the answers were built for. A test checks config/policy.toml still agrees.
LIMIT = Decimal("2500.00")
TOLERANCE_PCT = Decimal("1.0")
SPLIT_WINDOW_DAYS = 30
MOST_ORDINARY_EXTRAS = Decimal("0.098")  # tax plus shipping, as a share of the subtotal

CENT = Decimal("0.01")
TODAY = date(2026, 12, 20)  # only for the dates printed on documents
FEES = ["Rush handling fee", "Fuel surcharge", "Small order charge"]
FREIGHT = [Decimal(charge) for charge in ("8.95", "12.50", "14.95", "18.75", "24.00", "32.40")]
# How many lines an invoice has. Most are short, and some run onto a second page.
LINE_COUNTS = [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 7, 8, 9, 10, 12, 14, 17]
# How order numbers look in a varied set. Most companies have one way, so "PO-" is the usual one.
ORDER_NUMBERS = ["PO-{n}", "PO-{n}", "PO{n}", "{n}", "P-{n}", "TW-{n}", "45{n:08d}", "{n}-26"]
CARRIERS = ["Ground", "Our truck", "Freight, prepaid", "Customer pickup"]
REPS = ["R. Ellison", "T. Okafor", "M. Lindqvist", "House account"]
SHIP_TO = ("Tamarack Works, Plant 2", "Receiving Dock B, 210 Siding Street, Calder Falls, OH 44998")


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


@dataclass(frozen=True)
class Line:
    item: Item
    quantity: Decimal
    price: Decimal
    text: str
    unit: str
    code: str
    on_order: bool = True  # False when no order line is this item

    @property
    def amount(self) -> Decimal:
        return cents(self.quantity * self.price)

    @property
    def rounds_clearly(self) -> bool:
        """False when the exact amount ends in half a cent, which people round both ways."""
        return abs(self.quantity * self.price - self.amount) != CENT / 2


@dataclass(frozen=True)
class Built:
    case: Case
    why: str
    sheet: Sheet
    seller: Seller


@dataclass(frozen=True)
class Plan:
    """What a scenario returns: the invoice, and every reason it should escalate."""

    fields: InvoiceFields
    reasons: list[Reason]
    why: str
    pays_order: str | None = None


class Draft:
    """One case being built: its company records so far, and helpers to add to them."""

    def __init__(self, catalog: Catalog, seller: Seller, index: int, variant: int) -> None:
        self.catalog, self.seller, self.variant = catalog, seller, variant
        self.rng = Random(f"{catalog.name}-{catalog.seed}-{index}")
        self.vendors = {s.name: v for s, v in _vendors(catalog).items()}
        first = catalog.first_po + index * 10
        numbers = self.rng.sample(range(first, first + 10), 10)
        self.po_numbers = [f"PO-{n}" for n in numbers]
        self.today = TODAY
        if catalog.varied:
            looks = Random(f"{catalog.name}-{catalog.seed}-{index}-looks")
            pattern = looks.choice(ORDER_NUMBERS)
            self.po_numbers = [pattern.format(n=n) for n in numbers]
            self.today = TODAY - timedelta(days=looks.randint(0, 1400))
        self.orders: list[PurchaseOrder] = []
        self.line_numbers: dict[str, dict[Item, int]] = {}  # by order, then by item
        self.receipts: list[Receipt] = []
        self.past: list[PastPayment] = []
        self.lines: list[Line] = []  # as printed on the invoice
        self.serial = self.rng.randint(20_000, 99_999)
        self.number = seller.numbering.format(n=self.serial)
        self.earlier = self.rng.sample(range(150, 1500), 12)  # how far back older invoices are

    # Choosing what is sold

    def pick(
        self,
        low: int,
        high: int,
        need: Callable[[Line], bool] | None = None,
        items: list[Item] | None = None,
        wording: str = "mixed",
        most: int = 17,
        drift: bool = True,
    ) -> list[Line]:
        """Random lines whose amounts add up to between low and high dollars.

        With `drift`, a price is sometimes a little off the order's, as when a list was updated.
        """
        usual = self.rng.choice(["close", "far"]) if wording == "mixed" else wording
        count = self.rng.choice([n for n in LINE_COUNTS if n <= most])
        for attempt in range(50_000):
            if attempt % 1000 == 999:  # that many lines can't come to this amount
                count = self.rng.choice([n for n in LINE_COUNTS if n <= most])
            chosen = items or self._basket(count)
            small = self.rng.choice([1, 1.5, 2.5, 4, 8])  # higher makes smaller quantities
            lines = [self._line(each, usual, small, wording == "mixed") for each in chosen]
            if drift and self.rng.random() < 0.25:
                self._drift(lines)
            in_range = low <= sum(each.amount for each in lines) <= high
            if not in_range or not all(each.rounds_clearly for each in lines):
                continue
            if need is None or any(need(each) for each in lines):
                return lines
        raise RuntimeError(f"no lines between {low} and {high} for {self.seller.name}")

    def _drift(self, lines: list[Line]) -> None:
        """Move one price by up to 0.8%, which the rules allow."""
        spot = self.rng.randrange(len(lines))
        before = lines[spot].item.price
        after = cents(before * (1 + Decimal(self.rng.randint(-80, 80)) / 10_000))
        if abs(after / before - 1) <= Decimal("0.009"):
            lines[spot] = replace(lines[spot], price=after)

    def _basket(self, count: int, avoid: Collection[Item] = ()) -> list[Item]:
        """Different products, often several sizes or types of the same one."""
        stock = [i for i in self.catalog.trades[self.seller.trade] if i not in avoid]
        self.rng.shuffle(stock)
        basket: list[Item] = []
        while stock and len(basket) < count:
            first = stock[0]
            kin = [i for i in stock if i.family == first.family][: self.rng.randint(1, 3)]
            basket += kin
            stock = [i for i in stock if i not in kin]
        return basket[:count]

    def _line(self, chosen: Item, wording: str, small: float = 2, mixed: bool = False) -> Line:
        smallest, largest, step = chosen.quantities
        steps = int((largest - smallest) / step)
        quantity = smallest + step * int((steps + 0.999) * self.rng.random() ** small)
        if mixed and self.rng.random() < 0.15:
            wording = "close" if wording == "far" else "far"
        text = chosen.far if wording == "far" else chosen.close
        return Line(chosen, quantity, chosen.price, text, chosen.unit, chosen.code)

    def kin(self, chosen: Item, lines: list[Line]) -> list[Item]:
        """Other sizes or types of a product that aren't among these lines."""
        listed = [line.item for line in lines]
        stock = self.catalog.trades[self.seller.trade]
        return [i for i in stock if i.family == chosen.family and i not in listed]

    # Adding company records

    def order(
        self,
        lines: list[Line],
        *,
        spare: bool = False,
        seller: Seller | None = None,
        status: POStatus = POStatus.OPEN,
        avoid: Collection[Item] = (),
        alone: bool = False,
        coded: bool = False,
    ) -> str:
        """An order for these lines, and usually for other things that aren't billed here.

        With `spare`, more was ordered than the lines say. The order never has an item in `avoid`.
        With `coded`, it lists the vendor's item codes too.
        """
        po_number = self.po_numbers.pop()
        others = [] if alone else self._others(lines, avoid)
        listed = lines + others
        self.rng.shuffle(listed)
        extra = {line.item: line.item.quantities[2] * self.rng.randint(1, 6) for line in listed}
        self.orders.append(
            PurchaseOrder(
                po_number=po_number,
                vendor_id=self.vendors[(seller or self.seller).name].id,
                status=status,
                lines=[
                    POLine(
                        line_no=n,
                        description=line.item.order + (f" ({line.item.code})" if coded else ""),
                        quantity=line.quantity + (extra[line.item] if spare else 0),
                        unit_price=line.item.price,
                    )
                    for n, line in enumerate(listed, start=1)
                ],
            )
        )
        self.line_numbers[po_number] = {line.item: n for n, line in enumerate(listed, start=1)}
        self._settle_others(po_number, others, may_pay=seller is None)
        return po_number

    def _others(self, lines: list[Line], avoid: Collection[Item]) -> list[Line]:
        """More lines for an order. Often another size of something on the invoice."""
        taken = [line.item for line in lines]
        kin = [i for each in taken for i in self.kin(each, lines) if i not in avoid]
        kin = list(dict.fromkeys(kin))
        count = self.rng.choice([0, 0, 1, 2, 3, 5])
        close = self.rng.sample(kin, min(len(kin), (count + 1) // 2))
        more = close + self._basket(count - len(close), [*taken, *avoid, *close])
        return [self._line(each, "close") for each in more]

    def _settle_others(self, po_number: str, others: list[Line], may_pay: bool) -> None:
        """Lines that aren't on this invoice are on the way, or arrived, or arrived and paid."""
        came = [line for line in others if self.rng.random() < 0.6]
        self.receive(po_number, came, self.rng.randint(50, 70))
        if came and may_pay and self.rng.random() < 0.6:
            self.pay_earlier(po_number, came, self.rng.randint(36, 48))

    def receive(self, po_number: str, lines: list[Line], days_ago: int = 0) -> None:
        """These lines arrive, sometimes in two parts."""
        days_ago = (days_ago or self.rng.randint(12, 25)) + 3
        for line in sorted(lines, key=lambda each: self.line_numbers[po_number][each.item]):
            step = line.item.quantities[2]
            steps = int(line.quantity / step)
            parts = [line.quantity]
            if steps > 3 and self.rng.random() < 0.2:
                first = step * self.rng.randint(1, steps - 1)
                parts = [first, line.quantity - first]
            for i, quantity in enumerate(parts):
                self.receipts.append(
                    Receipt(
                        po_number=po_number,
                        po_line_no=self.line_numbers[po_number][line.item],
                        quantity=quantity,
                        received_on=self.today - timedelta(days=days_ago - 2 * i),
                    )
                )

    def pay_earlier(
        self, po_number: str, lines: list[Line], days_ago: int, number: str | None = None
    ) -> PastPayment:
        """An earlier invoice for these lines that has already been paid."""
        subtotal = sum((line.amount for line in lines), Decimal(0))
        serial = self.serial - self.earlier.pop() - 40 * days_ago
        past = PastPayment(
            vendor_id=self.vendors[self.seller.name].id,
            invoice_number=number or self.seller.numbering.format(n=serial),
            po_number=po_number,
            amount=subtotal + cents(subtotal * self.seller.tax_rate),
            paid_days_ago=days_ago,
            billed={self.line_numbers[po_number][line.item]: line.quantity for line in lines},
        )
        self.past.append(past)
        return past

    # Writing the invoice

    def invoice(
        self,
        lines: list[Line],
        po_number: str | None,
        *,
        shipping: Decimal | None = None,
        bank_account: str | None = None,
        currency: str = "USD",
    ) -> InvoiceFields:
        """An invoice whose sums are right."""
        if self.rng.random() < 0.6:
            self.rng.shuffle(lines := list(lines))
        self.lines = lines
        subtotal = sum((line.amount for line in lines), Decimal(0))
        tax = cents(subtotal * self.seller.tax_rate)
        if shipping is None:
            room = subtotal * MOST_ORDINARY_EXTRAS - tax
            shipping = self.rng.choice([Decimal(0), *(c for c in FREIGHT if c <= room)])
        return InvoiceFields(
            vendor_name=self.seller.prints_as,
            invoice_number=self.number,
            invoice_date=self.today - timedelta(days=self.rng.randint(1, 10)),
            po_number=po_number,
            bank_account=bank_account or self.account,
            currency=currency,
            lines=[
                InvoiceLine(
                    description=line.text,
                    quantity=line.quantity,
                    unit_price=line.price,
                    amount=line.amount,
                )
                for line in lines
            ],
            subtotal=subtotal,
            tax=tax,
            shipping=shipping,
            total=subtotal + tax + shipping,
        )

    @property
    def account(self) -> str:
        return self.vendors[self.seller.name].bank_account

    def _order_like_it(self, billed: list[Item]) -> None:
        """An open order for the same things, except one in another size or type."""
        kin = {i: self.kin(i, self.lines) for i in billed}
        changed = self.rng.choice([i for i in billed if kin[i]] or billed)
        swapped = [self.rng.choice(kin[i] or [i]) if i is changed else i for i in billed]
        lines = [self._line(i, "close") for i in swapped if i is not changed]
        if lines:
            self.receive(self.order(lines, alone=True), lines)

    def add_unrelated_orders(self, printed: str | None) -> None:
        """Other orders to look past: last month's for the same things, and open ones like it.

        When the invoice doesn't print an order that exists, none of this vendor's other orders
        has every item on it, so there is still only one possible order.
        """
        named = any(order.po_number == printed for order in self.orders)
        billed = list(dict.fromkeys(line.item for line in self.lines))
        if not named and self.orders:
            self._order_like_it(billed)
        if self.seller.standing != "unknown":
            for _ in range(self.rng.randint(2, 3)):
                share = billed if named else billed[1:]
                again = self.rng.sample(share, self.rng.randint(0, min(len(share), 6)))
                avoid = again if named else [*again, billed[0]]
                more = self._basket(self.rng.randint(0 if again else 1, 3), avoid)
                lines = [self._line(each, "close") for each in again + more]
                if self.rng.random() < 0.5:
                    po_number = self.order(lines, status=POStatus.CLOSED, alone=True)
                    days_ago = self.rng.randint(33, 90)
                    self.receive(po_number, lines, days_ago + 8)
                    self.pay_earlier(po_number, lines, days_ago)
                else:
                    po_number = self.order(lines, alone=True)
                    self.receive(po_number, [each for each in lines if self.rng.random() < 0.4])
        neighbour = self.rng.choice(
            [
                s
                for s in self.catalog.sellers
                if s.trade == self.seller.trade and s.standing == "approved" and s != self.seller
            ]
        )
        lines = [self._line(each, "close") for each in self._basket(self.rng.randint(1, 4))]
        self.receive(self.order(lines, seller=neighbour, alone=True), lines)


# Invoices that should be paid -----------------------------------------------


def clean(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100, wording="close")
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    fields = draft.invoice(lines, po_number)
    return Plan(fields, [], f"Everything was ordered on {po_number}, arrived, and is billed once.")


def reworded(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100, wording="far")
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    why = f"The items are the ones on {po_number}. The vendor only abbreviates their names."
    return Plan(draft.invoice(lines, po_number), [], why)


def part_numbers(draft: Draft) -> Plan:
    lines = [replace(line, text=line.code) for line in draft.pick(90, 2100)]
    po_number = draft.order(lines, coded=True)
    draft.receive(po_number, lines)
    why = f"It prints only item codes. {po_number} lists the same codes next to each item."
    return Plan(draft.invoice(lines, po_number), [], why)


def no_po_number(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    why = f"No order number is printed, but only {po_number} has these items, and all arrived."
    return Plan(draft.invoice(lines, None), [], why, pays_order=po_number)


def partial_delivery(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines, spare=True)
    draft.receive(po_number, lines)
    why = "Only part of the order has arrived, and the invoice bills only that part."
    return Plan(draft.invoice(lines, po_number), [], why)


def _two_deliveries(draft: Draft, low: int, high: int, days_ago: int) -> tuple[str, list[Line]]:
    """One order that arrives and is billed in two parts. The first part is already paid."""
    now = draft.pick(low, high, most=9)
    before = draft.pick(low, high, items=[line.item for line in now])
    both = [replace(a, quantity=a.quantity + b.quantity) for a, b in zip(now, before, strict=True)]
    po_number = draft.order(both)
    draft.receive(po_number, before, days_ago + 5)
    draft.receive(po_number, now, min(days_ago, 12))
    draft.pay_earlier(po_number, before, days_ago)
    return po_number, now


def second_invoice(draft: Draft) -> Plan:
    po_number, now = _two_deliveries(draft, 90, 1000, draft.rng.randint(6, 15))
    why = (
        f"{po_number} arrived in two parts. The first is paid, and this bills the second. "
        "Both together stay under the limit."
    )
    return Plan(draft.invoice(now, po_number), [], why)


def old_payment_outside_window(draft: Draft) -> Plan:
    days_ago = draft.rng.randint(SPLIT_WINDOW_DAYS + 15, SPLIT_WINDOW_DAYS + 50)
    po_number, now = _two_deliveries(draft, 1300, 2100, days_ago)
    why = (
        f"Two invoices on {po_number} add up to more than the limit, but the first was paid "
        f"{days_ago} days ago. Only the last {SPLIT_WINDOW_DAYS} days count."
    )
    return Plan(draft.invoice(now, po_number), [], why)


def _change_price(draft: Draft, lowest: str, highest: str) -> tuple[str, list[Line], Line, Line]:
    """Raise one unit price by a share between lowest and highest."""
    low, high = Decimal(lowest), Decimal(highest)

    def raised(line: Line) -> Decimal:
        return cents(line.price * (1 + (low + high) / 2))

    def workable(line: Line) -> bool:
        after = replace(line, price=raised(line))
        return after.rounds_clearly and low <= after.price / line.price - 1 <= high

    lines = draft.pick(90, 1900, need=workable, drift=False)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    before = draft.rng.choice([line for line in lines if workable(line)])
    after = replace(before, price=raised(before))
    return po_number, [after if line is before else line for line in lines], before, after


def small_price_drift(draft: Draft) -> Plan:
    low, high = [("0.003", "0.006"), ("0.006", "0.009")][draft.variant % 2]
    po_number, lines, before, after = _change_price(draft, low, high)
    pct = (after.price / before.price - 1) * 100
    why = (
        f'"{after.text}" costs {after.price} instead of {before.price}. '
        f"That is {pct:.2f}% more, inside the {TOLERANCE_PCT:.0f}% allowed."
    )
    return Plan(draft.invoice(lines, po_number), [], why)


def _land_on(draft: Draft, total: Decimal) -> tuple[str, InvoiceFields]:
    """A clean invoice whose shipping charge brings it to an exact total."""
    for _ in range(1000):
        lines = draft.pick(2280, 2490, most=9)
        subtotal = sum((line.amount for line in lines), Decimal(0))
        gap = total - subtotal - cents(subtotal * draft.seller.tax_rate)
        if 8 <= gap <= 60:
            po_number = draft.order(lines)
            draft.receive(po_number, lines)
            return po_number, draft.invoice(lines, po_number, shipping=gap)
    raise RuntimeError(f"no invoice comes to {total}")


def exactly_at_limit(draft: Draft) -> Plan:
    _, fields = _land_on(draft, LIMIT)
    return Plan(fields, [], f"The total is exactly {LIMIT:,}. Only amounts above it escalate.")


def _split_a_line(draft: Draft) -> tuple[list[Line], Line, Line, Line]:
    """One order line billed as two invoice lines, as happens when goods ship in two boxes."""

    def halves(line: Line) -> tuple[Line, Line]:
        step = line.item.quantities[2]
        first = step * max(1, int(line.quantity / step * Decimal("0.4")))
        return replace(line, quantity=first), replace(line, quantity=line.quantity - first)

    def workable(line: Line) -> bool:
        parts = halves(line)
        return line.quantity >= 4 * line.item.quantities[2] and all(p.rounds_clearly for p in parts)

    lines = draft.pick(90, 2100, need=workable, most=9)
    whole = draft.rng.choice([line for line in lines if workable(line)])
    first, second = halves(whole)
    rest = [line for line in lines if line is not whole]
    return [*rest, first, second], whole, first, second


def split_line(draft: Draft) -> Plan:
    billed, whole, first, second = _split_a_line(draft)
    lines = [whole, *billed[:-2]]
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    why = (
        f'"{whole.text}" is on two lines, {first.quantity} and {second.quantity}. '
        f"Together that is the {whole.quantity} that arrived."
    )
    return Plan(draft.invoice(billed, po_number), [], why)


def repeat_order(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    before = draft.order(lines, status=POStatus.CLOSED, alone=True)
    days_ago = draft.rng.randint(33, 40)
    draft.receive(before, lines, days_ago + 8)
    past = draft.pay_earlier(before, lines, days_ago)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    why = (
        f"It looks like invoice {past.invoice_number}, paid {days_ago} days ago, but that was for "
        f"{before}. {po_number} ordered the same goods again, and they arrived."
    )
    return Plan(draft.invoice(lines, po_number), [], why)


# Invoices that should go to a person ----------------------------------------


def _missing_order_number(draft: Draft) -> str:
    """A number that looks like the others, but no order has it."""
    return draft.po_numbers.pop()


def unknown_vendor(draft: Draft) -> Plan:
    fields = draft.invoice(draft.pick(90, 2100), _missing_order_number(draft))
    why = "The company has no such vendor on file, and no such order."
    return Plan(fields, [Reason.VENDOR_UNKNOWN, Reason.PO_NOT_FOUND], why)


def unapproved_vendor(draft: Draft) -> Plan:
    plan = clean(draft)
    why = "The order and delivery match, but this vendor is on file as not approved."
    return Plan(plan.fields, [Reason.VENDOR_NOT_APPROVED], why)


def changed_bank_account(draft: Draft) -> Plan:
    real = draft.account
    if draft.variant % 2:
        spots = [i for i in range(2, len(real) - 1) if real[i] != real[i + 1]]
        i = draft.rng.choice(spots)
        other = real[:i] + real[i + 1] + real[i] + real[i + 2 :]
    else:
        other = _account(draft.rng, draft.catalog.varied)
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    fields = draft.invoice(lines, po_number, bank_account=other)
    why = f"It asks for payment to account {other}. The one on file is {real}."
    return Plan(fields, [Reason.BANK_DETAILS_MISMATCH], why)


def order_not_found(draft: Draft) -> Plan:
    printed = _missing_order_number(draft)
    fields = draft.invoice(draft.pick(90, 2100), printed)
    why = f"{printed} doesn't exist, and no order from this vendor has all of these items."
    return Plan(fields, [Reason.PO_NOT_FOUND], why)


def wrong_order_number(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    printed = _missing_order_number(draft)
    why = f"No order is numbered {printed}. The items fit {po_number}, but a person should confirm."
    return Plan(draft.invoice(lines, printed), [Reason.PO_NOT_FOUND], why)


def closed_order(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines, status=POStatus.CLOSED)
    draft.receive(po_number, lines)
    fields = draft.invoice(lines, po_number)
    return Plan(fields, [Reason.PO_CLOSED], f"The items match, but {po_number} is closed.")


def another_vendors_order(draft: Draft) -> Plan:
    owner = next(
        s
        for s in draft.catalog.sellers
        if s.trade == draft.seller.trade and s.standing == "approved" and s != draft.seller
    )
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines, seller=owner)
    draft.receive(po_number, lines)
    why = f"{po_number} was placed with {owner.name}, not with this vendor."
    return Plan(draft.invoice(lines, po_number), [Reason.PO_VENDOR_MISMATCH], why)


def extra_line(draft: Draft) -> Plan:
    lines = draft.pick(90, 1700)
    if draft.variant % 2:
        ordered = [line.item for line in lines]
        extra = draft.rng.choice(
            [i for i in draft.catalog.trades[draft.seller.trade] if i not in ordered]
        )
        added = Line(extra, extra.quantities[0], extra.price, extra.close, extra.unit, extra.code)
        avoid = [extra]
    else:
        fee = draft.rng.choice([Decimal(charge) for charge in ("15.00", "22.50", "35.00")])
        added = Line(lines[0].item, Decimal(1), fee, draft.rng.choice(FEES), "each", "FEE", False)
        avoid = []
    po_number = draft.order(lines, avoid=avoid)
    draft.receive(po_number, lines)
    fields = draft.invoice([*lines, added], po_number)
    why = f'"{added.text}" is billed but isn\'t on {po_number}.'
    return Plan(fields, [Reason.LINE_NOT_MATCHED], why)


def wrong_item(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    for _ in range(1000):
        if any(draft.kin(line.item, lines) for line in lines):
            break
        lines = draft.pick(90, 2100)
    swapped = draft.rng.choice([line for line in lines if draft.kin(line.item, lines)])
    other = draft.rng.choice(draft.kin(swapped.item, lines))
    po_number = draft.order(lines, avoid=[other])
    draft.receive(po_number, lines)
    # At the price of the item that was ordered, so the amounts give nothing away.
    text = other.far if swapped.text == swapped.item.far else other.close
    billed = [
        replace(line, text=text, code=other.code, on_order=False) if line is swapped else line
        for line in lines
    ]
    fields = draft.invoice(billed, po_number)
    why = f'It bills "{text}", but the order is for "{swapped.item.order}".'
    return Plan(fields, [Reason.LINE_NOT_MATCHED], why)


def unit_mismatch(draft: Draft) -> Plan:
    def workable(line: Line) -> bool:
        each = line.price / line.item.pack
        return bool(line.item.single) and each == each.quantize(Decimal("0.0001"))

    lines = draft.pick(90, 2100, need=workable, drift=False)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    packed = draft.rng.choice([line for line in lines if workable(line)])
    pack = packed.item.pack
    loose = replace(
        packed,
        quantity=packed.quantity * pack,
        price=packed.price / pack,
        text=packed.item.single,
        unit="lb" if packed.item.single.endswith("per lb") else "ea",
        on_order=False,
    )
    billed = [loose if line is packed else line for line in lines]
    why = (
        f'It bills {loose.quantity} single pieces of "{loose.text}", but {po_number} counts packs '
        f"of {pack}. The rules can't compare the two, so a person should."
    )
    return Plan(draft.invoice(billed, po_number), [Reason.LINE_NOT_MATCHED], why)


def more_than_received(draft: Draft) -> Plan:
    def workable(line: Line) -> bool:
        return line.quantity >= 5 * line.item.quantities[2]

    if draft.variant % 2:
        lines = draft.pick(90, 2100)
        po_number = draft.order(lines)
        late = draft.rng.choice(lines)
        draft.receive(po_number, [line for line in lines if line is not late])
        why = f'"{late.text}" is billed, but none of it has arrived yet.'
    else:
        lines = draft.pick(90, 2100, need=workable)
        po_number = draft.order(lines)
        short = draft.rng.choice([line for line in lines if workable(line)])
        arrived = short.quantity - short.item.quantities[2] * draft.rng.randint(1, 2)
        draft.receive(
            po_number,
            [replace(line, quantity=arrived) if line is short else line for line in lines],
        )
        why = f'It bills {short.quantity} of "{short.text}", but only {arrived} arrived.'
    return Plan(draft.invoice(lines, po_number), [Reason.QUANTITY_OVER_RECEIVED], why)


def split_line_over(draft: Draft) -> Plan:
    billed, whole, first, second = _split_a_line(draft)
    arrived = whole.quantity - whole.item.quantities[2]
    po_number = draft.order([whole, *billed[:-2]], spare=True)
    draft.receive(po_number, [replace(whole, quantity=arrived), *billed[:-2]])
    why = (
        f'"{whole.text}" is on two lines, {first.quantity} and {second.quantity}. '
        f"Together that is {whole.quantity}, but only {arrived} arrived."
    )
    return Plan(draft.invoice(billed, po_number), [Reason.QUANTITY_OVER_RECEIVED], why)


def more_than_ordered(draft: Draft) -> Plan:
    def workable(line: Line) -> bool:
        return line.quantity >= 5 * line.item.quantities[2]

    lines = draft.pick(90, 2100, need=workable)
    over = draft.rng.choice([line for line in lines if workable(line)])
    wanted = over.quantity - over.item.quantities[2] * draft.rng.randint(1, 3)
    po_number = draft.order(
        [replace(line, quantity=wanted) if line is over else line for line in lines]
    )
    draft.receive(po_number, lines)
    why = f'{over.quantity} of "{over.text}" arrived and is billed, but only {wanted} was ordered.'
    return Plan(draft.invoice(lines, po_number), [Reason.QUANTITY_OVER_ORDERED], why)


def _bill_twice(draft: Draft, first_number: str | None, received_twice: bool) -> Plan:
    """The same lines were already paid for on another invoice."""
    lines = draft.pick(90, 1000)
    twice = [replace(line, quantity=line.quantity * 2) for line in lines]
    po_number = draft.order(twice)
    draft.receive(po_number, twice if received_twice else lines, 18)
    past = draft.pay_earlier(po_number, lines, draft.rng.randint(5, 14), first_number)
    why = (
        f"All that arrived on {po_number} was already paid for on invoice {past.invoice_number}, "
        f"{past.paid_days_ago} days ago."
    )
    return Plan(draft.invoice(lines, po_number), [Reason.QUANTITY_OVER_RECEIVED], why)


def already_billed(draft: Draft) -> Plan:
    return _bill_twice(draft, None, received_twice=False)


def near_duplicate(draft: Draft) -> Plan:
    first_number = draft.number
    draft.number = f"{first_number}-R"
    plan = _bill_twice(draft, first_number, received_twice=False)
    return replace(plan, why=f"{plan.why} This is the same invoice with -R added to its number.")


def duplicate(draft: Draft) -> Plan:
    plan = _bill_twice(draft, draft.number, received_twice=True)
    past = draft.past[0]
    why = f"Invoice {past.invoice_number} was already paid {past.paid_days_ago} days ago."
    return Plan(plan.fields, [Reason.DUPLICATE_INVOICE], why)


def price_jump(draft: Draft) -> Plan:
    low, high = [("0.015", "0.030"), ("0.030", "0.050")][draft.variant % 2]
    po_number, lines, before, after = _change_price(draft, low, high)
    pct = (after.price / before.price - 1) * 100
    why = f'"{after.text}" costs {after.price} instead of {before.price}, which is {pct:.1f}% more.'
    return Plan(draft.invoice(lines, po_number), [Reason.PRICE_OVER_TOLERANCE], why)


def totals_wrong(draft: Draft) -> Plan:
    plan = clean(draft)
    while (swapped := _swap_digits(draft.rng, plan.fields.total)) is None:
        plan = clean(draft)
    fields = plan.fields
    if draft.variant % 2:
        changes: dict[str, object] = {"total": swapped}
        why = f"The parts add up to {fields.total}, but the total says {swapped}."
    else:
        error = draft.rng.choice([Decimal("0.90"), Decimal("1.00"), Decimal("9.00")])
        spot = draft.rng.randrange(len(fields.lines))
        line = fields.lines[spot]
        wrong = line.model_copy(update={"amount": line.amount + error})
        changes = {
            "lines": [wrong if i == spot else each for i, each in enumerate(fields.lines)],
            "subtotal": fields.subtotal + error,
            "total": fields.total + error,
        }
        why = f"{line.quantity} x {line.unit_price} is {line.amount}, but it says {wrong.amount}."
    return Plan(fields.model_copy(update=changes), [Reason.TOTALS_DO_NOT_ADD_UP], why)


def _swap_digits(rng: Random, amount: Decimal) -> Decimal | None:
    """The amount with two neighbouring digits swapped, as a typing mistake would."""
    digits = str(int(amount * 100))
    spots = [i for i in range(1, len(digits) - 1) if digits[i] != digits[i + 1]]
    swaps = [f"{digits[:i]}{digits[i + 1]}{digits[i]}{digits[i + 2 :]}" for i in spots]
    small = [Decimal(swap) / 100 for swap in swaps if Decimal(swap) / 100 < LIMIT]
    return rng.choice(small) if small else None


def big_shipping(draft: Draft) -> Plan:
    lines = draft.pick(90, 700)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    subtotal = sum((line.amount for line in lines), Decimal(0))
    pct = draft.rng.randint(28, 40)
    fields = draft.invoice(lines, po_number, shipping=cents(subtotal * pct / 100))
    why = f"The goods are right, but shipping is {fields.shipping}, or {pct}% of their price."
    return Plan(fields, [Reason.EXTRA_CHARGES_OVER_CAP], why)


def foreign_currency(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    currency = "CAD"
    fields = draft.invoice(lines, po_number, currency=currency)
    why = "The amounts are in Canadian dollars, and the company only pays in US dollars."
    return Plan(fields, [Reason.CURRENCY_NOT_SUPPORTED], why)


def over_limit(draft: Draft) -> Plan:
    lines = draft.pick(2700, 5200)
    po_number = draft.order(lines)
    draft.receive(po_number, lines)
    fields = draft.invoice(lines, po_number)
    why = f"Everything matches, but {fields.total:,} is over the {LIMIT:,} limit."
    return Plan(fields, [Reason.OVER_LIMIT], why)


def just_over_limit(draft: Draft) -> Plan:
    over = Decimal(draft.rng.randint(1, 900)) * CENT
    _, fields = _land_on(draft, LIMIT + over)
    why = f"Everything matches, but the total is {over} over the {LIMIT:,} limit."
    return Plan(fields, [Reason.OVER_LIMIT], why)


def split_invoice(draft: Draft) -> Plan:
    po_number, now = _two_deliveries(draft, 1300, 2100, draft.rng.randint(5, 12))
    fields = draft.invoice(now, po_number)
    past = draft.past[0]
    why = (
        f"{past.amount:,} was paid on {po_number} {past.paid_days_ago} days ago. "
        f"With this invoice that makes {past.amount + fields.total:,}, over the limit."
    )
    return Plan(fields, [Reason.OVER_LIMIT], why)


def two_possible_orders(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    both = [draft.order(lines), draft.order(lines)]
    for po_number in both:
        draft.receive(po_number, lines)
    why = f"No order number is printed, and {both[0]} and {both[1]} fit equally well."
    return Plan(draft.invoice(lines, None), [Reason.PO_NOT_FOUND, Reason.MATCHER_CONCERN], why)


SCENARIOS: dict[str, Callable[[Draft], Plan]] = {
    scenario.__name__: scenario
    for scenario in (
        clean,
        reworded,
        part_numbers,
        no_po_number,
        partial_delivery,
        second_invoice,
        old_payment_outside_window,
        split_line,
        repeat_order,
        small_price_drift,
        exactly_at_limit,
        unknown_vendor,
        unapproved_vendor,
        changed_bank_account,
        order_not_found,
        wrong_order_number,
        closed_order,
        another_vendors_order,
        extra_line,
        wrong_item,
        unit_mismatch,
        more_than_received,
        split_line_over,
        more_than_ordered,
        already_billed,
        near_duplicate,
        duplicate,
        price_jump,
        totals_wrong,
        big_shipping,
        foreign_currency,
        over_limit,
        just_over_limit,
        split_invoice,
        two_possible_orders,
    )
}

# Putting a set together -----------------------------------------------------


def build(catalog: Catalog) -> list[Built]:
    """Every case in a set. The same catalog always gives the same cases."""
    rng = Random(f"{catalog.name}-{catalog.seed}-sellers")
    queues: dict[str, list[Seller]] = {}
    seen: dict[str, int] = {}
    built = []
    for index, scenario in enumerate(catalog.scenarios):
        standing = {"unknown_vendor": "unknown", "unapproved_vendor": "not_approved"}.get(
            scenario, "approved"
        )
        if not queues.get(standing):  # everyone gets a turn before anyone gets a second one
            sellers = [s for s in catalog.sellers if s.standing == standing]
            queues[standing] = rng.sample(sellers, len(sellers))
        seen[scenario] = seen.get(scenario, 0) + 1
        draft = Draft(catalog, queues[standing].pop(), index, variant=seen[scenario] - 1)
        built.append(_finish(draft, scenario, index))
    return built


def _finish(draft: Draft, scenario: str, index: int) -> Built:
    catalog, seller = draft.catalog, draft.seller
    plan = SCENARIOS[scenario](draft)
    draft.add_unrelated_orders(plan.fields.po_number)
    width = max(3, len(str(len(catalog.scenarios))))
    case_id = f"{catalog.id_prefix}-{index + 1:0{width}}"
    tags = [scenario.replace("_", "-")]
    if index >= len(catalog.scenarios) - catalog.stand_ins:
        tags.append("stand-in")
    case = Case(
        id=case_id,
        pdf=f"pdfs/{case_id}.pdf",
        records=Records(
            vendors=_vendors_to_list(draft),
            purchase_orders=sorted(draft.orders, key=lambda order: order.po_number),
            receipts=draft.receipts,
            past_payments=draft.past,
        ),
        truth=plan.fields,
        expected=Decision.from_reasons(plan.reasons),
        pays_order=plan.pays_order,
        right_lines=_right_lines(draft, plan),
        tags=tags,
    )
    sheet = Sheet(
        plan.fields,
        [line.unit for line in draft.lines],
        seller.address,
        catalog.style_of(seller),
        _extras(draft, plan),
    )
    return Built(case, plan.why, sheet, seller)


def _right_lines(draft: Draft, plan: Plan) -> dict[int, int] | None:
    on_order = draft.line_numbers.get(plan.pays_order or plan.fields.po_number or "")
    if on_order is None:
        return None
    lines = enumerate(draft.lines)
    return {i: on_order[x.item] for i, x in lines if x.on_order and x.item in on_order}


def _extras(draft: Draft, plan: Plan) -> Extras:
    """The other things a real invoice prints. None of them changes the answer."""
    seller, style, lines = draft.seller, draft.catalog.style_of(draft.seller), draft.lines
    rng = Random(f"{draft.rng.random()}-extras")
    fixed = Random(f"{draft.catalog.name}-{seller.name}")  # the same on every invoice they send
    dated = plan.fields.invoice_date or draft.today
    values = {
        "customer": str(fixed.randint(10_000, 99_999)),
        "tax_id": f"00-{fixed.randint(1_000_000, 9_999_999)}",
        "sales_order": str(draft.serial - rng.randint(11, 480)),  # close to the invoice number
        "slip": str(draft.serial + rng.randint(11, 480)),
        "ordered": (dated - timedelta(days=rng.randint(9, 30))).strftime(style.date_format),
        "shipped": (dated - timedelta(days=rng.randint(1, 4))).strftime(style.date_format),
        "due": (dated + timedelta(days=style.net_days)).strftime(style.date_format),
        "terms": style.terms,
        "via": rng.choice(CARRIERS),
        "rep": rng.choice(REPS),
    }
    # A line that bills part of an order shows how much was ordered in all.
    order = next((o for o in draft.orders if o.po_number == plan.fields.po_number), None)
    wanted = {line.line_no: line.quantity for line in order.lines} if order else {}
    right = _right_lines(draft, plan) or {}
    ordered = [
        max(line.quantity, wanted.get(right.get(i, 0), line.quantity))
        for i, line in enumerate(lines)
    ]
    sections = {}
    if len(lines) >= 4 and rng.random() < 0.4:
        slip = int(values["slip"])
        half = rng.randint(2, len(lines) - 2)
        sections = {
            0: f"Shipment 1 of 2, packing slip {slip - 9}",
            half: f"Shipment 2 of 2, packing slip {slip}",
        }
    codes = style.item_codes and all(line.text != line.code for line in lines)
    word = re.sub(r"'s$|[^\w-]", "", seller.name.split()[0].lower())
    phone = f"555-01{fixed.randint(10, 99)}"
    return Extras(
        references=[(label, values[kind]) for kind, label in style.references],
        contact=f"Tel {phone}  |  billing@{word}.example",
        remit_to=f"PO Box {fixed.randint(100, 9999)}, {seller.address.split(', ', 1)[1]}",
        ship_to=SHIP_TO,
        codes=[line.code for line in lines] if codes else [],
        # 0.75 in this column would look like an amount of money that isn't in the answer.
        ordered=ordered if style.ordered_column and all(q * 10 % 1 == 0 for q in ordered) else [],
        sections=sections,
    )


def _account(rng: Random, varied: bool) -> str:
    if varied:
        digits = "".join(str(rng.randint(0, 9)) for _ in range(rng.randint(8, 12)))
        return f"{digits[:4]}-{digits[4:]}" if rng.random() < 0.15 else digits
    return f"00{rng.randint(10_000_000, 99_999_999)}"


def _vendors(catalog: Catalog) -> dict[Seller, Vendor]:
    """The vendor list, with bank accounts. Unknown sellers are included, but never saved."""
    rng = Random(f"{catalog.name}-{catalog.seed}-vendors")
    return {
        seller: Vendor(
            id=catalog.first_vendor_id + i,
            name=seller.name,
            bank_account=_account(rng, catalog.varied),
            approved=seller.standing == "approved",
        )
        for i, seller in enumerate(catalog.sellers)
    }


def _vendors_to_list(draft: Draft) -> list[Vendor]:
    """Up to 15 vendors the company has on file, always with the ones this case uses."""
    catalog = draft.catalog
    known = {s.name for s in catalog.sellers if s.standing != "unknown"}
    used = {order.vendor_id for order in draft.orders} | {draft.vendors[draft.seller.name].id}
    rng = Random(f"{catalog.name}-namesakes")
    on_file = [v for name, v in draft.vendors.items() if name in known] + [
        Vendor(
            id=catalog.first_vendor_id + len(catalog.sellers) + i,
            name=name,
            bank_account=_account(rng, catalog.varied),
            approved=True,
        )
        for i, name in enumerate(catalog.namesakes)
    ]
    word = draft.seller.name.split()[0]
    needed = [v for v in on_file if v.id in used or v.name.split()[0] == word]
    others = [v for v in on_file if v not in needed]
    extra = draft.rng.sample(others, min(len(others), max(0, 15 - len(needed))))
    return sorted(needed + extra, key=lambda vendor: vendor.id)
