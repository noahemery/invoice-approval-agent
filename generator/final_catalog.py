"""Vendors and wording for the final test set, which is scored once per finished model.

Don't open this while working on a model, its prompts or its training data. See CLAUDE.md.
"""

from random import Random

from generator import final_layouts, practice_catalog
from generator.made_up import Words, sellers, style, trades
from generator.shapes import Catalog, in_order

SEED = 20261224
VENDORS = 96

WORDS = Words(
    starts=[
        *("Bram", "Clo", "Dunn", "Ever", "Fitch", "Garn", "Hart", "Ing", "Jory", "Kirk"),
        *("Lam", "Mere", "Nor", "Oving", "Pres", "Quill", "Ros", "Sut", "Trev", "Whit"),
        *("Yel", "Zan"),
    ],
    ends=[
        *("aby", "bourne", "cliffe", "don", "ester", "grave", "ingham", "kirk", "lock"),
        *("minster", "over", "port", "sby", "tree", "vern", "wyn"),
    ],
    streets=[
        *("Signal Hill Road", "Canning Street", "W. Trolley Avenue", "Old Mint Lane"),
        *("Business Route 6", "Kilnworks Way", "Ferry Landing", "Observatory Circle"),
        *("12th Street NW", "Granary Row"),
    ],
    towns=[
        *("Alder Gap, VT 05999", "Brightwater Crossing, WA 98999", "Conover Mills, SC 29999"),
        *("Dry Fork, OK 73999", "Emmerton, NY 14999", "Fort Lindell, CO 80999"),
        *("Gable Rock, ME 04999", "Halverson, ND 58999"),
    ],
    trades={
        "optics": (
            ["Optical", "Lens & Frame", "Vision Products"],
            {
                "part": ["Magnifier lamp", "Lens cleaning station", "Binocular harness", "Loupe"],
                "wear": ["Reading glasses", "Eyeglass pouch"],
                "metal": ["Hinge screw", "Nose pad arm"],
                "liquid": ["Lens cleaner"],
            },
            {"Lens grinding": "hr"},
        ),
        "beekeeping": (
            ["Apiary Supply", "Bee & Honey", "Hive Company"],
            {
                "wear": ["Beekeeper veil", "Ventilated jacket"],
                "large": ["Hive stand", "Honey extractor", "Brood box"],
                "liquid": ["Honey jar", "Sugar syrup feeder"],
                "part": ["Queen excluder", "Hive tool", "Smoker"],
            },
            {"Beeswax": "lb"},
        ),
        "locks": (
            ["Lock & Key", "Security Hardware", "Safe Company"],
            {
                "metal": ["Padlock", "Deadbolt", "Key blank", "Door chain", "Strike plate"],
                "part": ["Keypad lock", "Cylinder", "Door closer", "Cash drawer"],
            },
            {"Rekeying": "hr"},
        ),
        "craft": (
            ["Arts & Crafts", "Studio Supply", "Pottery"],
            {
                "sheet": ["Watercolor paper", "Linoleum block", "Stretched canvas"],
                "liquid": ["Ceramic glaze", "Screen printing ink", "Craft varnish"],
                "part": ["Loop tool", "Kiln shelf post", "Banding wheel"],
            },
            {"Stoneware clay": "lb", "Kiln firing": "hr"},
        ),
        "pool": (
            ["Pool & Spa", "Aquatics", "Water Treatment"],
            {
                "liquid": ["Pool algaecide", "Water clarifier", "Muriatic acid"],
                "part": ["Skimmer basket", "Pool pump", "Chlorine feeder", "Vacuum head"],
                "large": ["Pool ladder", "Leaf net pole"],
                "wear": ["Swim cap"],
            },
            {"Backwash hose": "ft", "Pool opening": "hr"},
        ),
        "archive": (
            ["Archival", "Library & Museum", "Bindery"],
            {
                "sheet": ["Archival box", "Map folder", "Polyester sleeve", "Mat board"],
                "roll": ["Book repair tape", "Linen hinging tape"],
                "wear": ["Cotton handling glove"],
                "part": ["Bone folder", "Humidity card", "Book truck wheel"],
            },
            {"Book cloth": "yd", "Conservation work": "hr"},
        ),
        "climbing": (
            ["Rope & Rescue", "Rigging", "Tower & Climbing"],
            {
                "metal": ["Carabiner", "Swivel", "Rope grab", "Quick link"],
                "wear": ["Climbing harness", "Rope glove", "Chest harness"],
                "part": ["Belay device", "Pulley", "Edge protector"],
            },
            {"Static rope": "ft", "Rope inspection": "hr"},
        ),
        "filtration": (
            ["Filtration", "Compressed Air", "Pump & Filter"],
            {
                "part": [
                    *("Coalescing element", "Dust collector bag", "Regulator", "Drain valve"),
                    *("Diaphragm pump", "Dryer cartridge"),
                ],
                "metal": ["Barbed adapter", "Camlock"],
                "liquid": ["Compressor lubricant"],
            },
            {"Suction hose": "ft", "Compressor service": "hr"},
        ),
    },
    labels={
        "number": [
            *("Invoice no.", "Invoice number", "Invoice #", "Bill number", "Invoice reference"),
            *("Inv. No", "Invoice", "Sales invoice no.", "Bill #"),
        ],
        "order": [
            *("PO number", "Purchase order", "PO No", "Your P.O. number", "PO reference"),
            *("Customer purchase order", "Purch. order", "Ordered under PO"),
        ],
        "item": [
            *("Description", "Item", "Product", "Item name", "Merchandise", "Product or service"),
            *("Part description", "Line description"),
        ],
        "total": [
            *("Total due", "Total", "Amount due", "Invoice amount", "Balance to pay"),
            *("Total owed", "Payable now", "Total this invoice"),
        ],
        "note": [
            "Returns need written approval.",
            "Thank you.",
            "Please write the invoice number on your check.",
            "A late fee applies after the due date.",
            "",
        ],
    },
    references={
        "customer": ["Customer ID", "Cust #", "Patron no.", "Sold-to code"],
        "sales_order": ["SO no.", "Order confirmation", "Project", "Our job"],
        "slip": ["Shipper no.", "Load", "Packing list", "Freight bill"],
        "ordered": ["Order placed", "Order dt."],
        "shipped": ["Left warehouse", "Shipped on", "Ship dt."],
        "due": ["Payable by", "Net due date", "Pay on or before"],
        "terms": ["Terms", "Pay terms"],
        "via": ["Route", "Shipping method"],
        "rep": ["Account manager", "Written by"],
        "tax_id": ["FEIN", "Taxpayer no."],
    },
)

rng = Random(SEED)
designs = [final_layouts.LAYOUTS[i % len(final_layouts.LAYOUTS)] for i in range(VENDORS)]
rng.shuffle(designs)

CATALOG = Catalog(
    name="final",
    id_prefix="f",
    seed=SEED,
    first_vendor_id=30_001,
    first_po=81_000,
    trades=trades(WORDS),
    sellers=sellers(WORDS, designs, rng),
    namesakes=[],
    styles=[style(WORDS, rng) for _ in range(VENDORS)],
    # Four times the practice mix, which has every scenario and pays half.
    scenarios=in_order({name: 4 * n for name, n in practice_catalog.COUNTS.items()}, SEED),
    varied=True,
)
