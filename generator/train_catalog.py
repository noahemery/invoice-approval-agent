"""A training set of any size, for the fine-tuned reader.

Hundreds of vendors, each with its own design from mixed_layouts.py. None of its vendors, products
or designs appear in the sets used for scoring, so a model trained on it can be scored fairly.
"""

from dataclasses import replace
from random import Random

from generator import practice_catalog
from generator.made_up import Words, sellers, style, trades
from generator.mixed_layouts import mix
from generator.shapes import Catalog, Style, in_order

VENDORS = 600

WORDS = Words(
    starts=[
        *("Alder", "Bex", "Corv", "Dapple", "Elms", "Fern", "Gull", "Hob", "Ickle", "Jasper"),
        *("Knot", "Lantern", "Marl", "Night", "Osier", "Plum", "Quartz", "Rook", "Silver"),
        *("Tumble", "Under", "Van", "Wicker", "Yarrow", "Ash", "Black", "Copper", "Drift"),
        *("Ember", "Frost", "Granite", "Hollow", "Iron", "Juniper", "Kestrel", "Loch", "Moss"),
        *("North", "Oak", "Pine", "Raven", "Stone", "Thistle", "Upland", "West", "Zeph"),
    ],
    ends=[
        *("wick", "moor", "vale", "croft", "garth", "holt", "wing", "nail", "bury", "field"),
        *("wood", "by", "owe", "bank", "brook", "ley", "haven", "lea", "stead", "hill"),
        *("ridge", "ford", "mere", "ton", "worth", "dale", "well", "shaw", "mont", "ham"),
    ],
    streets=[
        *("Tannery Road", "Linden Avenue", "Weir Lane", "Railhead Drive", "Millrace Pike"),
        *("Sawmill Court", "N. Harbor Street", "Industrial Parkway", "County Road 9", "5th Avenue"),
        *("State Route 44", "Commerce Way", "Quarry Loop", "E. Depot Street", "Orchard Boulevard"),
    ],
    towns=[
        *("Marrow Creek, OH 45998", "Port Ansel, IN 47998", "Hollins Ferry, KY 42998"),
        *("Bristow Falls, TN 38999", "Cedar Notch, PA 19699", "Dunmere, WV 26999"),
        *("Eastlake Junction, MI 49999", "Fallow Springs, MO 65999", "Grantley, IL 62999"),
        *("Hartwell Bay, NC 28999", "Ingram Heights, VA 24699", "Jessup Mills, GA 31999"),
    ],
    trades={
        "plumbing": (
            ["Plumbing Supply", "Pipe & Valve", "Plumbing Wholesale"],
            {
                "metal": ["Ball valve", "Copper elbow", "Pipe clamp", "Hose bibb", "Coupling"],
                "part": ["Toilet fill valve", "Sink trap", "Shower arm", "Water heater element"],
                "liquid": ["Pipe sealant", "Drain opener"],
            },
            {"Copper pipe": "ft"},
        ),
        "paint": (
            ["Paint & Coatings", "Paint Supply", "Decorating Supply"],
            {
                "liquid": ["Interior latex paint", "Wood stain", "Primer", "Epoxy floor coating"],
                "roll": ["Masking tape", "Drop cloth plastic"],
                "part": ["Paint roller cover", "Angled brush", "Putty knife", "Paint tray"],
            },
            {"Surface preparation": "hr"},
        ),
        "auto": (
            ["Auto Parts", "Fleet Supply", "Truck Parts"],
            {
                "part": [
                    *("Oil filter", "Brake pad set", "Wiper blade", "Spark plug", "Fan belt"),
                    *("Wheel bearing", "Headlight bulb"),
                ],
                "metal": ["Trailer hitch pin", "Hose fitting", "Battery terminal"],
                "liquid": ["Engine coolant", "Brake fluid"],
            },
            {"Diagnostic labor": "hr", "Fuel hose": "ft"},
        ),
        "lab": (
            ["Scientific", "Laboratory Supply", "Instruments"],
            {
                "liquid": ["Glass beaker", "Wash bottle", "Sample jar", "Graduated cylinder"],
                "wear": ["Exam glove", "Lab coat"],
                "part": ["Pipette", "Test tube rack", "Digital thermometer", "Stir bar"],
            },
            {"Calibration service": "hr"},
        ),
        "packaging": (
            ["Packaging", "Box & Carton", "Shipping Supply"],
            {
                "sheet": ["Corrugated carton", "Bubble mailer", "Poly bag", "Chipboard pad"],
                "roll": ["Packing tape", "Stretch film", "Strapping", "Label roll"],
                "part": ["Tape dispenser", "Pallet corner"],
            },
            {"Foam sheeting": "ft"},
        ),
        "furniture": (
            ["Furniture", "Seating", "Workspace Interiors"],
            {
                "large": [
                    *("Folding table", "Shelving unit", "Bookcase", "Privacy panel"),
                    *("Standing desk", "Storage bench"),
                ],
                "part": ["Task chair", "Monitor arm", "Chair caster", "Drawer pedestal"],
            },
            {"Furniture assembly": "hr"},
        ),
        "flooring": (
            ["Flooring", "Tile & Stone", "Floor Covering"],
            {
                "sheet": ["Porcelain tile", "Carpet tile", "Entrance mat", "Cork panel"],
                "large": ["Stair nosing", "Baseboard", "Transition strip"],
                "liquid": ["Floor adhesive", "Grout sealer"],
            },
            {"Sheet vinyl": "yd", "Floor installation": "hr"},
        ),
        "welding": (
            ["Welding Supply", "Metals", "Steel & Alloy"],
            {
                "metal": ["Contact tip", "Spring clamp", "Gas nozzle", "Cable lug"],
                "part": ["Welding helmet", "Grinding disc", "Magnetic square", "Electrode holder"],
                "wear": ["Welding glove", "Welding jacket"],
            },
            {"Filler rod": "lb", "Welding cable": "ft"},
        ),
        "hvac": (
            ["Heating & Cooling", "HVAC Supply", "Air Systems"],
            {
                "sheet": ["Pleated air filter", "Register grille", "Duct board"],
                "part": ["Thermostat", "Condensate pump", "Blower belt", "Capacitor", "Damper"],
                "roll": ["Foil tape"],
            },
            {"Service call labor": "hr", "Duct insulation": "ft"},
        ),
        "signs": (
            ["Signs & Graphics", "Sign Company", "Display Works"],
            {
                "sheet": [
                    *("Aluminum sign", "Vinyl banner", "Floor decal", "Parking sign"),
                    *("Window graphic", "Magnet sheet"),
                ],
                "metal": ["Sign standoff", "Flag bracket"],
                "large": ["Sidewalk sign", "Sign post"],
            },
            {"Sign design": "hr"},
        ),
        "uniforms": (
            ["Uniforms", "Workwear", "Apparel Supply"],
            {
                "wear": [
                    *("Work shirt", "Cargo trouser", "Polo shirt", "Fleece jacket", "Coverall"),
                    *("Rain poncho", "Knit cap", "Boot sock"),
                ],
                "part": ["Embroidered patch", "Garment rack"],
            },
            {"Alterations": "hr"},
        ),
        "lumber": (
            ["Lumber", "Millwork", "Timber & Panel"],
            {
                "large": ["Pine board", "Door casing", "Cedar fence picket", "Handrail"],
                "sheet": ["Plywood panel", "Lattice panel", "Particle board"],
                "metal": ["Joist hanger", "Lag screw"],
                "liquid": ["Wood glue"],
            },
            {"Hardwood moulding": "ft"},
        ),
        "controls": (
            ["Controls", "Automation", "Sensor Company"],
            {
                "part": [
                    *("Proximity sensor", "Limit switch", "Panel meter", "Relay module"),
                    *("Push button", "Solenoid coil", "Pressure switch"),
                ],
                "metal": ["Air fitting", "Cable gland", "Mounting bracket"],
            },
            {"Controls programming": "hr", "Pneumatic tubing": "ft"},
        ),
    },
    labels={
        "number": [
            *("Invoice no.", "Invoice #", "Inv. number", "Invoice", "Bill no.", "Document no."),
            *("Invoice number", "Inv #", "Invoice ID", "Our invoice", "Inv. no.", "Billing no."),
        ],
        "order": [
            *("PO number", "Purchase order", "Your PO", "PO #", "Customer PO", "P.O."),
            *(
                "Buyer order",
                "Your order no.",
                "P.O. number",
                "Cust. PO no.",
                "PO ref.",
                "Order (PO)",
            ),
        ],
        "item": [
            *("Description", "Item", "Product", "Details", "Material", "Goods", "Particulars"),
            *("Item description", "Product name", "Description of goods", "What you bought"),
        ],
        "total": [
            *("Total due", "TOTAL", "Invoice total", "Total", "Balance due", "Pay this amount"),
            *(
                "Amount due",
                "Grand total",
                "Total payable",
                "Please pay",
                "Total amount",
                "Net due",
            ),
        ],
        "note": [
            "Payment due within 30 days. Thank you for your business.",
            "Questions? Call 555-0100. Please quote the invoice number when paying.",
            "Net 30.",
            "Late payments may be charged interest.",
            "All sales subject to our standard terms.",
            "We appreciate your order.",
            "",
        ],
    },
    references={
        "customer": ["Customer no.", "Customer acct.", "Cust. ID", "Client", "Customer code"],
        "sales_order": ["Our order", "Sales order #", "Job no.", "S.O. #", "Ticket", "Work order"],
        "slip": ["Packing slip", "Delivery #", "Shipment", "B/L no.", "Tracking", "Pick ticket"],
        "ordered": ["Order date", "Ordered on", "Date ordered"],
        "shipped": ["Ship date", "Shipped", "Date shipped", "Delivered"],
        "due": ["Due date", "Pay by", "Due", "Payment due"],
        "terms": ["Terms", "Payment terms", "Terms of sale"],
        "via": ["Ship via", "Carrier", "Shipped by"],
        "rep": ["Sales rep", "Salesperson", "Contact"],
        "tax_id": ["Fed. tax ID", "EIN", "Tax ID"],
    },
)

# Order number labels that say neither "PO" nor "purchase". A quarter of the vendors use one.
OTHER_ORDER_LABELS = [
    *("Your order", "Customer order", "Your order #", "Client order no.", "Order you placed"),
    *("Per your order", "Order from you", "Ordered under", "Buyer's reference", "Cust. order"),
    *("Your reference", "Customer reference", "Your order ref.", "Order no. (yours)"),
    *("Order ref.", "Order on file", "Billed to order", "Buyer's order", "Order number"),
]

# The practice mix, with more part deliveries. Most orders arrive whole, and then the ordered and
# billed columns hold the same numbers, which can't teach a model to tell them apart.
COUNTS = practice_catalog.COUNTS | {"partial_delivery": 16, "second_invoice": 6}


def _style(rng: Random) -> Style:
    look = style(WORDS, rng)
    if rng.random() < 0.25:
        look = replace(look, order_label=rng.choice(OTHER_ORDER_LABELS))
    return replace(look, ordered_column=rng.random() < 0.45)


def catalog(count: int, seed: int) -> Catalog:
    rng = Random(f"train-{seed}")
    rounds = count // sum(COUNTS.values()) + 1
    scenarios = [name for r in range(rounds) for name in in_order(COUNTS, seed * 10_000 + r)]
    return Catalog(
        name="train",
        id_prefix="t",
        seed=seed,
        first_vendor_id=1001,
        first_po=100_000,
        trades=trades(WORDS),
        sellers=sellers(WORDS, [mix(rng) for _ in range(VENDORS)], rng),
        namesakes=[],
        styles=[_style(rng) for _ in range(VENDORS)],
        scenarios=scenarios[:count],
        varied=True,
    )
