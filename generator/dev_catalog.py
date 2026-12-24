"""Vendors and wording for the development set.

It is for trying things out: score on it as often as you like, but never train on it. Its vendors,
products and designs appear nowhere else.
"""

from random import Random

from generator import dev_layouts, practice_catalog
from generator.made_up import Words, sellers, style, trades
from generator.shapes import Catalog, in_order

SEED = 20261223
VENDORS = 48

WORDS = Words(
    starts=[
        *("Amber", "Birn", "Cald", "Dray", "Eller", "Fara", "Gosh", "Hazel", "Ives", "Kell"),
        *("Lyn", "Mil", "Nether", "Orr", "Pell", "Rush", "Skel", "Tarn", "Usk", "Wren"),
    ],
    ends=[
        *("ock", "combe", "den", "fell", "garth", "hurst", "low", "mark", "ness", "pool"),
        *("rigg", "sett", "thorpe", "wold", "yard"),
    ],
    streets=[
        *("Cooper's Yard", "Gantry Street", "S. Lockhouse Road", "Turnstile Avenue"),
        *("Highway 71 North", "Printers Alley", "Reservoir Drive", "Mercantile Plaza"),
    ],
    towns=[
        *("Abbot's Reach, WI 53999", "Belmere, KS 66999", "Corran Lake, MN 55999"),
        *("Dovetail, NE 68999", "Eskridge Point, OR 97999", "Foxglove, AR 72999"),
    ],
    trades={
        "medical": (
            ["Medical Supply", "Healthcare", "Surgical"],
            {
                "wear": ["Isolation gown", "Compression sleeve", "Procedure mask"],
                "roll": ["Elastic bandage", "Medical tape"],
                "part": ["Pulse oximeter", "Blood pressure cuff", "Sharps container"],
                "liquid": ["Hand sanitizer", "Saline solution"],
            },
            {"Equipment inspection": "hr"},
        ),
        "bicycle": (
            ["Cycle Works", "Bicycle Trade", "Wheel Company"],
            {
                "part": ["Rear derailleur", "Disc rotor", "Saddle", "Pedal", "Bottom bracket"],
                "metal": ["Chainring bolt", "Spoke nipple", "Seatpost clamp"],
                "wear": ["Cycling jersey", "Rain cover"],
            },
            {"Brake housing": "ft", "Wheel truing": "hr"},
        ),
        "music": (
            ["Music", "Sound & Stage", "Audio"],
            {
                "part": ["Microphone", "Snare drum head", "Guitar tuner", "Speaker grille"],
                "large": ["Keyboard stand", "Speaker stand", "Equipment case"],
                "roll": ["Gaffer tape", "Stage marking tape"],
            },
            {"Speaker cable": "ft", "Sound system setup": "hr"},
        ),
        "farm": (
            ["Farm & Ranch", "Feed and Seed", "Agricultural"],
            {
                "large": ["Feed trough", "Tube gate", "Grain scoop"],
                "metal": ["Fence insulator", "Gate hinge", "Hog ring"],
                "wear": ["Milking glove", "Rubber boot"],
                "liquid": ["Udder wash", "Tractor hydraulic fluid"],
            },
            {"Cracked corn": "lb", "Fence repair": "hr"},
        ),
        "marine": (
            ["Marine", "Boat Supply", "Chandlery"],
            {
                "metal": ["Deck cleat", "Anchor shackle", "Bow eye", "Rope thimble"],
                "part": ["Bilge pump", "Navigation light", "Life ring", "Boat fender"],
                "liquid": ["Hull cleaner", "Marine varnish"],
            },
            {"Dock line": "ft", "Hull cleaning": "hr"},
        ),
        "theater": (
            ["Theatrical", "Costume & Set", "Scenic"],
            {
                "sheet": ["Color gel", "Foam scenery board", "Muslin flat"],
                "wear": ["Stagehand glove", "Dance shoe", "Wig cap"],
                "part": ["Stage light clamp", "Fog machine", "Curtain track carrier"],
            },
            {"Velour drape": "yd", "Set building": "hr"},
        ),
    },
    labels={
        "number": [
            *("Invoice no.", "Invoice number", "Tax invoice no.", "Invoice code", "Inv/No"),
            *("Number of this invoice", "Invoice", "Document"),
        ],
        "order": [
            *("PO number", "Your purchase order", "Purchase order no.", "Against your order"),
            *("Buyer's PO", "PO", "Customer's order no."),
        ],
        "item": ["Description", "Article", "Item and size", "Goods or service", "What", "Detail"],
        "total": [
            *("Total due", "To pay", "Total to pay", "Amount payable", "Sum due", "Final total"),
            *("Invoice total", "Now due"),
        ],
        "note": [
            "Please check goods on arrival. Claims within 7 days.",
            "Thanks for your business!",
            "Interest is charged on late payment.",
            "",
        ],
    },
    references={
        "customer": ["Account ref.", "Customer number", "Buyer code"],
        "sales_order": ["Job", "Our ref. (order)", "Sales order", "Quote no."],
        "slip": ["Dispatch note", "Consignment", "Delivery note no.", "Waybill"],
        "ordered": ["Ordered", "Date of order"],
        "shipped": ["Dispatched", "Date sent"],
        "due": ["Pay before", "Latest payment date", "Due on"],
        "terms": ["Payment", "Credit terms"],
        "via": ["Sent by", "Freight carrier"],
        "rep": ["Your contact", "Served by"],
        "tax_id": ["Employer ID no.", "Tax reg. no."],
    },
)

rng = Random(SEED)
designs = [dev_layouts.LAYOUTS[i % len(dev_layouts.LAYOUTS)] for i in range(VENDORS)]
rng.shuffle(designs)

CATALOG = Catalog(
    name="dev",
    id_prefix="d",
    seed=SEED,
    first_vendor_id=20_001,
    first_po=52_000,
    trades=trades(WORDS),
    sellers=sellers(WORDS, designs, rng),
    namesakes=[],
    styles=[style(WORDS, rng) for _ in range(VENDORS)],
    # Twice the practice mix, which has every scenario and pays half.
    scenarios=in_order({name: 2 * n for name, n in practice_catalog.COUNTS.items()}, SEED),
    varied=True,
)
