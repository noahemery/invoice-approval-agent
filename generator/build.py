"""Builds each case so that its right answer is known in advance.

A scenario starts from an order, a delivery and an invoice that agree, then
changes one thing on purpose. The answer is written down next to that change.
Nothing here runs the payment gate.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from random import Random

from generator.shapes import Catalog, Item, Seller, Sheet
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

CENT = Decimal("0.01")
TODAY = date(2026, 12, 20)  # only for the dates printed on documents
FEES = ["Rush handling fee", "Fuel surcharge", "Account service charge"]


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


@dataclass(frozen=True)
class Line:
    item: Item
    quantity: Decimal
    price: Decimal
    text: str
    unit: str

    @property
    def amount(self) -> Decimal:
        return cents(self.quantity * self.price)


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
        self.po_numbers = [f"PO-{n}" for n in self.rng.sample(range(first, first + 10), 10)]
        self.orders: list[PurchaseOrder] = []
        self.receipts: list[Receipt] = []
        self.past: list[PastPayment] = []
        self.units: list[str] = []
        self.number = seller.numbering.format(n=self.rng.randint(10_000, 99_999))

    # Choosing what is sold

    def pick(
        self,
        low: int,
        high: int,
        need: Callable[[Line], bool] | None = None,
        items: list[Item] | None = None,
        wording: str = "mixed",
    ) -> list[Line]:
        """Random lines whose amounts add up to between low and high dollars."""
        stock = self.catalog.trades[self.seller.trade]
        for _ in range(50_000):
            chosen = items or self.rng.sample(stock, self.rng.randint(1, 5))
            lines = [self._line(each, wording) for each in chosen]
            exact = all(each.amount == each.quantity * each.price for each in lines)
            in_range = low <= sum(each.amount for each in lines) <= high
            if exact and in_range and (need is None or any(need(each) for each in lines)):
                return lines
        raise RuntimeError(f"no lines between {low} and {high} for {self.seller.name}")

    def _line(self, chosen: Item, wording: str) -> Line:
        smallest, largest, step = chosen.quantities
        quantity = smallest + step * self.rng.randint(0, int((largest - smallest) / step))
        texts = {"close": chosen.close, "far": chosen.far}
        text = texts.get(wording) or self.rng.choice([chosen.close, chosen.far])
        return Line(chosen, quantity, chosen.price, text, chosen.unit)

    # Adding company records

    def order(
        self,
        lines: list[Line],
        *,
        spare: bool = False,
        seller: Seller | None = None,
        status: POStatus = POStatus.OPEN,
    ) -> str:
        """An order for these lines. With `spare`, more was ordered than the lines say."""
        po_number = self.po_numbers.pop()
        self.orders.append(
            PurchaseOrder(
                po_number=po_number,
                vendor_id=self.vendors[(seller or self.seller).name].id,
                status=status,
                lines=[
                    POLine(
                        line_no=n,
                        description=line.item.order,
                        quantity=line.quantity * 2 if spare else line.quantity,
                        unit_price=line.item.price,
                    )
                    for n, line in enumerate(lines, start=1)
                ],
            )
        )
        return po_number

    def receive(self, po_number: str, quantities: list[Decimal], days_ago: int = 0) -> None:
        when = TODAY - timedelta(days=(days_ago or self.rng.randint(12, 25)) + 3)
        for n, quantity in enumerate(quantities, start=1):
            if quantity:
                self.receipts.append(
                    Receipt(po_number=po_number, po_line_no=n, quantity=quantity, received_on=when)
                )

    def pay_earlier(
        self, po_number: str, lines: list[Line], days_ago: int, number: str | None = None
    ) -> PastPayment:
        """An earlier invoice for these lines that has already been paid."""
        subtotal = sum((line.amount for line in lines), Decimal(0))
        past = PastPayment(
            vendor_id=self.vendors[self.seller.name].id,
            invoice_number=number or self.seller.numbering.format(n=self.rng.randint(1000, 9999)),
            po_number=po_number,
            amount=subtotal + cents(subtotal * self.seller.tax_rate),
            paid_days_ago=days_ago,
            billed={n: line.quantity for n, line in enumerate(lines, start=1)},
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
        """An invoice whose sums are right. Lines come in a different order than on the PO."""
        lines = self.rng.sample(lines, len(lines))
        self.units = [line.unit for line in lines]
        subtotal = sum((line.amount for line in lines), Decimal(0))
        tax = cents(subtotal * self.seller.tax_rate)
        if shipping is None:
            share = self.rng.choice(["0", "0", "0.010", "0.015", "0.020", "0.025"])
            shipping = cents(subtotal * Decimal(share))
        return InvoiceFields(
            vendor_name=self.seller.prints_as,
            invoice_number=self.number,
            invoice_date=TODAY - timedelta(days=self.rng.randint(1, 10)),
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

    def add_unrelated_orders(self, lines: list[str]) -> None:
        """Other orders to look past. None contains anything that is on the invoice."""
        neighbours = [
            s
            for s in self.catalog.sellers
            if s.trade == self.seller.trade and s.standing == "approved" and s != self.seller
        ]
        known = self.seller.standing != "unknown"
        on_file = {line.description for order in self.orders for line in order.lines}
        for seller in [self.seller] * (2 * known) + [self.rng.choice(neighbours)]:
            stock = [
                each
                for each in self.catalog.trades[seller.trade]
                if each.order not in on_file
                and not {each.close, each.far, each.lookalike} & set(lines)
            ]
            chosen = [self._line(each, "close") for each in self.rng.sample(stock, 2)]
            status = self.rng.choice([POStatus.OPEN, POStatus.OPEN, POStatus.CLOSED])
            po_number = self.order(chosen, seller=seller, status=status)
            if status is POStatus.CLOSED or self.rng.random() < 0.5:
                self.receive(po_number, _quantities(chosen))


def _quantities(lines: list[Line]) -> list[Decimal]:
    return [line.quantity for line in lines]


def _names(lines: list[Line]) -> str:
    return ", ".join(f'"{line.text}"' for line in lines)


# Invoices that should be paid -----------------------------------------------


def clean(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100, wording="close")
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    fields = draft.invoice(lines, po_number)
    return Plan(fields, [], f"Everything was ordered on {po_number}, arrived, and is billed once.")


def reworded(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100, wording="far")
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    why = f"The items are the ones on {po_number}. The vendor only abbreviates their names."
    return Plan(draft.invoice(lines, po_number), [], why)


def no_po_number(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    why = f"No order number is printed, but only {po_number} has these items, and all arrived."
    return Plan(draft.invoice(lines, None), [], why, pays_order=po_number)


def partial_delivery(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines, spare=True)
    draft.receive(po_number, _quantities(lines))
    why = "Only half of the order has arrived, and the invoice bills only that half."
    return Plan(draft.invoice(lines, po_number), [], why)


def _two_deliveries(draft: Draft, low: int, high: int, days_ago: int) -> tuple[str, list[Line]]:
    """One order that arrives and is billed in two parts. The first part is already paid."""
    now = draft.pick(low, high)
    for _ in range(1000):
        before = draft.pick(low, high, items=[line.item for line in now])
        if all(a.quantity != b.quantity for a, b in zip(now, before, strict=True)):
            break
    both = [replace(a, quantity=a.quantity + b.quantity) for a, b in zip(now, before, strict=True)]
    po_number = draft.order(both)
    draft.receive(po_number, _quantities(before), days_ago + 5)
    draft.receive(po_number, _quantities(now), min(days_ago, 12))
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
        whole = line.quantity == int(line.quantity)
        return whole and low <= raised(line) / line.price - 1 <= high

    lines = draft.pick(90, 1900, need=workable)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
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
        lines = draft.pick(2280, 2490)
        subtotal = sum((line.amount for line in lines), Decimal(0))
        gap = total - subtotal - cents(subtotal * draft.seller.tax_rate)
        if 8 <= gap <= 60:
            po_number = draft.order(lines)
            draft.receive(po_number, _quantities(lines))
            return po_number, draft.invoice(lines, po_number, shipping=gap)
    raise RuntimeError(f"no invoice comes to {total}")


def exactly_at_limit(draft: Draft) -> Plan:
    _, fields = _land_on(draft, LIMIT)
    return Plan(fields, [], f"The total is exactly {LIMIT:,}. Only amounts above it escalate.")


# Invoices that should go to a person ----------------------------------------


def _missing_order_number(draft: Draft) -> str:
    """An order number that no order has."""
    return f"PO-{int(draft.po_numbers[0][3:]) + 50_000}"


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
        other = _account(draft.rng)
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    fields = draft.invoice(lines, po_number, bank_account=other)
    why = f"It asks for payment to account {other}. The one on file is {real}."
    return Plan(fields, [Reason.BANK_DETAILS_MISMATCH], why)


def order_not_found(draft: Draft) -> Plan:
    printed = _missing_order_number(draft)
    fields = draft.invoice(draft.pick(90, 2100), printed)
    why = f"{printed} doesn't exist, and no order from this vendor has these items."
    return Plan(fields, [Reason.PO_NOT_FOUND], why)


def wrong_order_number(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    printed = _missing_order_number(draft)
    why = f"No order is numbered {printed}. The items fit {po_number}, but a person should confirm."
    return Plan(draft.invoice(lines, printed), [Reason.PO_NOT_FOUND], why)


def closed_order(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines, status=POStatus.CLOSED)
    draft.receive(po_number, _quantities(lines))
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
    draft.receive(po_number, _quantities(lines))
    why = f"{po_number} was placed with {owner.name}, not with this vendor."
    return Plan(draft.invoice(lines, po_number), [Reason.PO_VENDOR_MISMATCH], why)


def extra_line(draft: Draft) -> Plan:
    lines = draft.pick(90, 1700)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    if draft.variant % 2:
        stock = draft.catalog.trades[draft.seller.trade]
        ordered = [line.item for line in lines]
        extra = draft.rng.choice([i for i in stock if i not in ordered and 5 < i.price < 120])
        added = Line(extra, Decimal(2), extra.price, extra.close, extra.unit)
    else:
        fee = Decimal(draft.rng.randint(25, 95))
        added = Line(lines[0].item, Decimal(1), fee, draft.rng.choice(FEES), "each")
    fields = draft.invoice([*lines, added], po_number)
    why = f'"{added.text}" is billed but isn\'t on {po_number}.'
    return Plan(fields, [Reason.LINE_NOT_MATCHED], why)


def wrong_item(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100, need=lambda line: line.item.lookalike is not None)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    swapped = draft.rng.choice([line for line in lines if line.item.lookalike])
    billed = [
        replace(line, text=line.item.lookalike or "") if line is swapped else line for line in lines
    ]
    fields = draft.invoice(billed, po_number)
    why = f'It bills "{swapped.item.lookalike}", but the order is for "{swapped.item.order}".'
    return Plan(fields, [Reason.LINE_NOT_MATCHED], why)


def more_than_received(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100, need=lambda line: line.quantity > line.item.quantities[2])
    po_number = draft.order(lines)
    fields = draft.invoice(lines, po_number)
    if draft.variant % 2:
        why = f"{po_number} is right, but nothing on it has arrived."
    else:
        short = next(line for line in lines if line.quantity > line.item.quantities[2])
        step = short.item.quantities[2]
        arrived = step * draft.rng.randint(1, int(short.quantity / step) - 1)
        draft.receive(po_number, [arrived if line is short else line.quantity for line in lines])
        why = f'It bills {short.quantity} of "{short.text}", but only {arrived} arrived.'
    return Plan(fields, [Reason.QUANTITY_OVER_RECEIVED], why)


def more_than_ordered(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    over = draft.rng.choice(lines)
    ordered = [
        replace(line, quantity=line.quantity / 2) if line is over else line for line in lines
    ]
    po_number = draft.order(ordered)
    draft.receive(po_number, _quantities(lines))
    why = f'{over.quantity} of "{over.text}" arrived and is billed, but half that was ordered.'
    return Plan(draft.invoice(lines, po_number), [Reason.QUANTITY_OVER_ORDERED], why)


def _bill_twice(draft: Draft, first_number: str | None, received_twice: bool) -> Plan:
    """The same lines were already paid for on another invoice."""
    lines = draft.pick(90, 1000)
    po_number = draft.order(lines, spare=True)
    arrived = [line.quantity * 2 if received_twice else line.quantity for line in lines]
    draft.receive(po_number, arrived, 18)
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
    low, high = [("0.015", "0.030"), ("0.080", "0.150")][draft.variant % 2]
    po_number, lines, before, after = _change_price(draft, low, high)
    pct = (after.price / before.price - 1) * 100
    why = f'"{after.text}" costs {after.price} instead of {before.price}, which is {pct:.1f}% more.'
    return Plan(draft.invoice(lines, po_number), [Reason.PRICE_OVER_TOLERANCE], why)


def totals_wrong(draft: Draft) -> Plan:
    fields = clean(draft).fields
    error = Decimal(draft.rng.randint(1000, 9000)) * CENT
    if draft.variant % 2:
        changes: dict[str, object] = {"total": fields.total + error}
        why = f"The parts add up to {fields.total}, but the total says {fields.total + error}."
    else:
        first, *others = fields.lines
        wrong = first.model_copy(update={"amount": first.amount + error})
        changes = {
            "lines": [wrong, *others],
            "subtotal": fields.subtotal + error,
            "total": fields.total + error,
        }
        why = (
            f"{first.quantity} x {first.unit_price} is {first.amount}, "
            f"but that line says {wrong.amount}."
        )
    return Plan(fields.model_copy(update=changes), [Reason.TOTALS_DO_NOT_ADD_UP], why)


def big_shipping(draft: Draft) -> Plan:
    lines = draft.pick(200, 1400)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    subtotal = sum((line.amount for line in lines), Decimal(0))
    pct = draft.rng.randint(45, 60)
    fields = draft.invoice(lines, po_number, shipping=cents(subtotal * pct / 100))
    why = f"The goods are right, but shipping is {fields.shipping}, or {pct}% of their price."
    return Plan(fields, [Reason.EXTRA_CHARGES_OVER_CAP], why)


def foreign_currency(draft: Draft) -> Plan:
    lines = draft.pick(90, 2100)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
    currency = draft.rng.choice(["CAD", "EUR"])
    fields = draft.invoice(lines, po_number, currency=currency)
    why = f"The amounts are in {currency}, and the company only pays in US dollars."
    return Plan(fields, [Reason.CURRENCY_NOT_SUPPORTED], why)


def over_limit(draft: Draft) -> Plan:
    lines = draft.pick(2700, 6000)
    po_number = draft.order(lines)
    draft.receive(po_number, _quantities(lines))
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
        draft.receive(po_number, _quantities(lines))
    why = f"No order number is printed, and {both[0]} and {both[1]} fit equally well."
    return Plan(draft.invoice(lines, None), [Reason.PO_NOT_FOUND, Reason.MATCHER_CONCERN], why)


SCENARIOS: dict[str, Callable[[Draft], Plan]] = {
    scenario.__name__: scenario
    for scenario in (
        clean,
        reworded,
        no_po_number,
        partial_delivery,
        second_invoice,
        old_payment_outside_window,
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
        more_than_received,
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
    draft.add_unrelated_orders([line.description for line in plan.fields.lines])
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
        tags=tags,
    )
    sheet = Sheet(plan.fields, draft.units, seller.address, catalog.style_of(seller))
    return Built(case, plan.why, sheet, seller)


def _account(rng: Random) -> str:
    return f"00{rng.randint(10_000_000, 99_999_999)}"


def _vendors(catalog: Catalog) -> dict[Seller, Vendor]:
    """The vendor list, with bank accounts. Unknown sellers are included, but never saved."""
    rng = Random(f"{catalog.name}-{catalog.seed}-vendors")
    return {
        seller: Vendor(
            id=catalog.first_vendor_id + i,
            name=seller.name,
            bank_account=_account(rng),
            approved=seller.standing == "approved",
        )
        for i, seller in enumerate(catalog.sellers)
    }


def _vendors_to_list(draft: Draft) -> list[Vendor]:
    """Up to 15 vendors the company has on file, always with the ones this case uses."""
    known = {s.name for s in draft.catalog.sellers if s.standing != "unknown"}
    used = {order.vendor_id for order in draft.orders} | {draft.vendors[draft.seller.name].id}
    on_file = [v for name, v in draft.vendors.items() if name in known]
    needed = [v for v in on_file if v.id in used]
    others = [v for v in on_file if v.id not in used]
    extra = draft.rng.sample(others, min(len(others), 15 - len(needed)))
    return sorted(needed + extra, key=lambda vendor: vendor.id)
