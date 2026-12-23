"""A training set of any size, for the fine-tuned reader.

It uses the practice layouts and products with its own vendors. Nothing here
comes from the held-out set, so a model trained on it can still be scored fairly.
"""

from decimal import Decimal
from random import Random

from generator import practice_catalog, practice_layouts
from generator.shapes import Catalog, Seller, Style, in_order

FIRST_WORDS = [
    *("Alderwick", "Bexmoor", "Corvane", "Dapplecroft", "Elmsgate", "Fernhollow", "Gullwing"),
    *("Hobnail", "Icklebury", "Jasperfield", "Knotwood", "Lanternby", "Marlowe", "Nightjar"),
    *("Osierbank", "Plumbrook", "Quartzley", "Rookhaven", "Silverlea", "Tumblestone"),
    *("Underhill", "Vantry", "Wickerby", "Yarrowdale"),
]
LAST_WORDS = {
    "hardware": ["Hardware", "Bolt Company", "Tool & Fastener", "Builders Supply"],
    "office": ["Office Products", "Stationers", "Business Supply", "Paper Co."],
    "cleaning": ["Janitorial", "Cleaning Products", "Facility Supply", "Hygiene Co."],
    "safety": ["Safety Products", "Protective Gear", "Safety & Rescue", "Work Safety Co."],
}
NUMBERING = ["INV-{n}", "{n}", "INV{n}", "26-{n}", "{n}/26", "I.{n}", "NO-{n}", "{n}-A"]
STREETS = ["Tannery Road", "Linden Avenue", "Weir Lane", "Railhead Drive", "Millrace Pike"]
TOWNS = ["Marrow Creek, OH 45998", "Port Ansel, IN 47998", "Hollins Ferry, KY 42998"]
LABELS = {
    "customer": ["Customer no.", "Account", "Cust. ID", "Client"],
    "sales_order": ["Our order", "Sales order #", "Job no.", "S.O. #", "Ticket"],
    "slip": ["Packing slip", "Delivery #", "Shipment", "B/L no."],
    "ordered": ["Order date"],
    "shipped": ["Ship date", "Shipped"],
    "due": ["Due date", "Pay by"],
    "terms": ["Terms"],
    "via": ["Ship via"],
    "rep": ["Sales rep"],
    "tax_id": ["Fed. tax ID"],
}
VENDORS = 64


def catalog(count: int, seed: int) -> Catalog:
    rng = Random(f"train-{seed}")
    pairs = [(a, t, b) for a in FIRST_WORDS for t, words in LAST_WORDS.items() for b in words]
    sellers = [
        Seller(
            name=f"{first} {last}",
            prints_as=f"{first} {last}",
            trade=trade,
            layout=practice_layouts.LAYOUTS[i % len(practice_layouts.LAYOUTS)],
            numbering=rng.choice(NUMBERING),
            address=f"{rng.randint(1, 999)} {rng.choice(STREETS)}, {rng.choice(TOWNS)}",
            tax_rate=Decimal(rng.choice(["0", "0.0400", "0.0575", "0.0600", "0.0700"])),
            standing="unknown" if i < 2 else "not_approved" if i < 4 else "approved",
        )
        for i, (first, trade, last) in enumerate(rng.sample(pairs, VENDORS))
    ]
    rounds = count // len(practice_catalog.CATALOG.scenarios) + 1
    scenarios = [
        name for r in range(rounds) for name in in_order(practice_catalog.COUNTS, seed * 10_000 + r)
    ]
    return Catalog(
        name="train",
        id_prefix="t",
        seed=seed,
        first_vendor_id=1001,
        first_po=100_000,
        trades=practice_catalog.TRADES,
        sellers=sellers,
        namesakes=[],
        styles=[_style(rng) for _ in range(VENDORS)],
        scenarios=scenarios[:count],
    )


def _style(rng: Random) -> Style:
    font, bold = rng.choice([("Helvetica", "Helvetica-Bold"), ("Times-Roman", "Times-Bold")])
    return Style(
        font=font,
        bold=bold,
        accent=rng.choice(["#1f4e79", "#7a1f3d", "#2f6b3a", "#444444", "#8a4b08", "#255e7e"]),
        date_format=rng.choice(
            ["%b %d, %Y", "%d %B %Y", "%Y-%m-%d", "%B %d, %Y", "%d-%b-%y", "%b. %d, %Y"]
        ),
        number_label=rng.choice(
            ["Invoice no.", "Invoice #", "Inv. number", "Invoice", "Bill no.", "Document no."]
        ),
        order_label=rng.choice(
            ["PO number", "Purchase order", "Your PO", "PO #", "Customer PO", "P.O.", "Buyer order"]
        ),
        item_label=rng.choice(["Description", "Item", "Product", "Details", "Material", "Goods"]),
        total_label=rng.choice(
            ["Total due", "TOTAL", "Invoice total", "Total", "Balance due", "Pay this amount"]
        ),
        note=rng.choice(
            [
                "Payment due within 30 days. Thank you for your business.",
                "Questions? Call 555-0100. Please quote the invoice number when paying.",
                "Net 30.",
                "Late payments may be charged interest.",
            ]
        ),
        references=tuple(
            (kind, rng.choice(LABELS[kind]))
            for kind in rng.sample(sorted(LABELS), rng.randint(2, 5))
        ),
        terms=rng.choice(["Net 30", "Net 15", "2% 10, net 30", "Due on receipt"]),
        item_codes=rng.random() < 0.6,
        ordered_column=rng.random() < 0.3,
        conditions=rng.random() < 0.1,
    )
