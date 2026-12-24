"""Vendors and wording for the second development set.

Misses on the first one shaped the training pages. This one shows whether the model got better at
new pages, or only at those. Never train on it, and don't shape training after it, or a third set
is needed.
"""

from dataclasses import replace
from random import Random

from generator import dev2_layouts, practice_catalog
from generator.made_up import Words, sellers, style, trades
from generator.shapes import Catalog, in_order

SEED = 20261225
VENDORS = 48

WORDS = Words(
    starts=[
        *("Aber", "Bosc", "Chet", "Dor", "Edge", "Flax", "Glen", "Heron", "Isle", "Jut"),
        *("Keld", "Lark", "Mussel", "Nib", "Otter", "Purl", "Reed", "Sorrel", "Teal", "Vetch"),
    ],
    ends=[
        *("beck", "cote", "dean", "eaves", "firth", "gill", "head", "keld", "lound", "nook"),
        *("royd", "scar", "toft", "wath", "wray"),
    ],
    streets=[
        *("Bobbin Street", "Cartwright Road", "N. Lantern Avenue", "Tollhouse Lane"),
        *("US Highway 12", "Packhorse Way", "Cistern Court", "Exchange Place"),
    ],
    towns=[
        *("Ashcombe, IA 50999", "Birchard, MT 59999", "Crane Harbor, MD 21999"),
        *("Delphine, LA 70999", "Elk Narrows, ID 83999", "Fennimore Hill, CT 06999"),
    ],
    trades={
        "printing_equipment": (
            ["Label Systems", "Barcode Supply", "Marking Products"],
            {
                "roll": ["Thermal ribbon", "Tag stock"],
                "part": ["Handheld scanner", "Print head", "Label applicator", "Platen roller"],
                "sheet": ["Shelf card", "Warning placard"],
            },
            {"Scanner repair": "hr"},
        ),
        "gym": (
            ["Fitness", "Athletic Supply", "Sporting Goods"],
            {
                "wear": ["Lifting strap", "Team jersey", "Knee sleeve"],
                "part": ["Resistance band", "Jump rope", "Kettlebell", "Medicine ball"],
                "large": ["Exercise mat", "Squat rack"],
                "liquid": ["Equipment disinfectant"],
            },
            {"Rubber gym flooring": "ft", "Treadmill service": "hr"},
        ),
        "masonry": (
            ["Masonry", "Brick & Block", "Concrete Products"],
            {
                "metal": ["Wedge anchor", "Rebar tie", "Masonry bit"],
                "part": ["Brick trowel", "Mortar mixer paddle", "Joint raker"],
                "liquid": ["Concrete sealer", "Bonding agent"],
                "large": ["Screed board", "Bull float"],
            },
            {"Chimney flashing": "ft", "Core drilling": "hr"},
        ),
        "pets": (
            ["Pet Supply", "Kennel Products", "Aquarium Company"],
            {
                "wear": ["Dog harness", "Grooming smock"],
                "large": ["Wire kennel", "Fish tank stand"],
                "part": ["Aquarium heater", "Water bowl", "Clipper blade"],
                "liquid": ["Pet shampoo", "Aquarium conditioner"],
            },
            {"Bird seed": "lb", "Kennel installation": "hr"},
        ),
        "sewing": (
            ["Sewing Center", "Textile Supply", "Upholstery"],
            {
                "metal": ["Snap fastener", "Grommet", "Zipper pull"],
                "part": ["Bobbin case", "Presser foot", "Rotary cutter"],
                "roll": ["Hem tape", "Elastic webbing"],
                "sheet": ["Pattern board"],
            },
            {"Upholstery vinyl": "yd", "Machine tune-up": "hr"},
        ),
        "weighing": (
            ["Scale Company", "Weighing Systems", "Test & Measure"],
            {
                "part": ["Load cell", "Bench scale", "Hanging scale", "Calibration weight"],
                "metal": ["Leveling foot", "Hook block"],
                "sheet": ["Scale pan liner"],
                "liquid": ["Contact cleaner"],
            },
            {"Scale certification": "hr", "Signal cable": "ft"},
        ),
    },
    labels={
        "number": [
            *("Invoice no.", "Invoice number", "Invoice #", "Invoice", "Inv. ref.", "Bill"),
            *("Invoice serial", "Invoice/bill no."),
        ],
        "order": [
            *("PO number", "Purchase order", "P.O. no.", "Your order was", "Order given by you"),
            *("Customer PO #", "On your instruction", "Client's order number", "PO/Order"),
        ],
        "item": ["Description", "Supplied", "Item", "Goods supplied", "Product", "Work and parts"],
        "total": [
            *("Total due", "Total", "Amount now due", "Pay in full", "Total charge", "To be paid"),
            *("Invoice total", "Owed"),
        ],
        "note": [
            "Please pay on time. It keeps us in business.",
            "Report shortages within 3 days.",
            "Prices include packing.",
            "",
        ],
    },
    references={
        "customer": ["Customer file", "Buyer ID", "Your account with us"],
        "sales_order": ["Our job no.", "Internal order", "Sales ref.", "Work ticket"],
        "slip": ["Pack slip", "Shipment ID", "Delivery ticket"],
        "ordered": ["Order taken", "Order received"],
        "shipped": ["Sent out", "Collected"],
        "due": ["Pay no later than", "Settle by"],
        "terms": ["Our terms", "Payment within"],
        "via": ["Moved by", "Delivery by"],
        "rep": ["Handled by", "Sold by"],
        "tax_id": ["Business tax no.", "Federal ID"],
    },
)

rng = Random(SEED)
designs = [dev2_layouts.LAYOUTS[i % len(dev2_layouts.LAYOUTS)] for i in range(VENDORS)]
rng.shuffle(designs)
sold_by = sellers(WORDS, designs, rng)
# Every vendor whose design has room for the ordered and still-to-come columns prints them.
looks = [style(WORDS, rng) for _ in range(VENDORS)]
looks = [
    replace(look, ordered_column=look.ordered_column or seller.layout is dev2_layouts.order_status)
    for look, seller in zip(looks, sold_by, strict=True)
]

CATALOG = Catalog(
    name="dev2",
    id_prefix="e",
    seed=SEED,
    first_vendor_id=40_001,
    first_po=64_000,
    trades=trades(WORDS),
    sellers=sold_by,
    namesakes=[],
    styles=looks,
    # Twice the practice mix, which has every scenario and pays half.
    scenarios=in_order({name: 2 * n for name, n in practice_catalog.COUNTS.items()}, SEED),
    varied=True,
)
