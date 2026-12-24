"""Makes up vendors and products in any number, from word lists that each set keeps to itself."""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from itertools import cycle
from random import Random

from generator.shapes import Item, Layout, Seller, Style

COLORS = ["black", "white", "grey", "blue", "red", "green", "tan", "silver"]
METALS = ["zinc", "stainless", "brass", "galvanized", "chrome", "nickel"]
# How a kind of product comes: its sizes, its colors or finishes, how it is sold, and the lowest
# and highest price of one.
Kind = tuple[list[str], list[str], list[tuple[str, int]], tuple[int, int]]
KINDS: dict[str, Kind] = {
    "metal": (
        ["1/4 in", "3/8 in", "1/2 in", "3/4 in", "1 in", "1-1/2 in", "2 in", "10 mm", "25 mm"],
        METALS,
        [("each", 1), ("pc", 1), ("box", 50), ("pack", 10), ("carton", 100)],
        (1, 30),
    ),
    "liquid": (
        ["250 ml", "500 ml", "1 qt", "1 gal", "5 gal", "12 oz"],
        ["clear", "white", "grey", "tan"],
        [("each", 1), ("can", 1), ("case", 12), ("case", 6)],
        (6, 70),
    ),
    "wear": (
        ["small", "medium", "large", "XL", "2XL"],
        ["black", "navy", "grey", "white", "tan", "orange"],
        [("each", 1), ("pair", 1), ("pack", 10), ("dozen", 12), ("box", 100)],
        (5, 80),
    ),
    "sheet": (
        ["8 x 10 in", "12 x 12 in", "12 x 18 in", "18 x 24 in", "24 x 36 in", "2 x 4 ft"],
        COLORS,
        [("each", 1), ("sheet", 1), ("carton", 20), ("pack", 10), ("bundle", 25)],
        (1, 60),
    ),
    "roll": (
        ["1 in x 60 yd", "2 in x 55 yd", "2 in x 110 yd", "3 in x 60 yd", "18 in x 1500 ft"],
        ["clear", "tan", "white", "black", "silver"],
        [("roll", 1), ("roll", 1), ("case", 24), ("case", 36), ("pack", 6)],
        (4, 40),
    ),
    "part": (
        ["no. 4", "no. 8", "type A", "type B", "series 20", "series 40", "model 110", "model 220"],
        ["standard", "heavy duty", "low profile", "extended", "compact"],
        [("each", 1), ("each", 1), ("pc", 1), ("set", 1), ("kit", 1), ("box", 10)],
        (6, 180),
    ),
    "large": (
        ["24 in", "30 in", "36 in", "48 in", "60 in", "72 in"],
        ["black", "white", "grey", "oak", "walnut", "beige"],
        [("each", 1), ("each", 1), ("set", 1)],
        (35, 420),
    ),
}
DETAILS = ["with mounting hardware", "replacement", "made to order", "contractor grade"]
BY_MEASURE = {"ft": "per foot", "lb": "per pound", "hr": "per hour", "yd": "per yard"}


# Said about any product. These also bring in characters that real catalogs use, because a model
# only learns to copy the ones it is trained on.
REMARKS = [
    *("30% recycled", "w/ label", "TrueFit™", "SureGrip®", "heat-resistant"),
    *("grade A+", "rated 140°F", "maker's seconds", "#2 finish", "color: assorted"),
    *("new & unused", "customer's logo"),
]


def with_marks(text: str) -> str:
    """Write sizes with marks: "24 x 36 in" becomes 24" x 36", and "no. 8" becomes #8."""
    text = re.sub(r"(\d\S*)( x )(\S+) (in|ft)\b", r"\1 \4\2\3 \4", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<=\d) in\b", '"', text, flags=re.IGNORECASE)
    text = re.sub(r"(?<=\d) ft\b", "'", text, flags=re.IGNORECASE)
    return re.sub(r"\bno\. (?=\d)", "#", text, flags=re.IGNORECASE)


def with_inch(text: str) -> str:
    """Write sizes the way some shops do: "1/2 in" becomes "1/2-inch"."""
    return re.sub(r"(?<=\d) in\b", "-inch", text, flags=re.IGNORECASE)


def terse(text: str) -> str:
    """Shorten words the way old inventory systems do: "Pipe clamp" becomes "PP CLMP"."""
    words = []
    for word in text.replace(",", "").split():
        rest = "".join(letter for letter in word[1:] if letter not in "aeiou")
        words.append((word[0] + rest)[:5] if word.isalpha() and len(word) > 3 else word)
    return " ".join(words).upper()


def stock(
    name: str, products: dict[str, list[str]], per_measure: dict[str, str], remarks: Iterator[str]
) -> list[Item]:
    """Two to four sizes or colors of each product. `per_measure` adds ones sold by the hour,
    foot or pound."""
    rng = Random(f"stock-{name}")
    code = rng.choice(["{letters}{n}", "{letters}-{n}", "{n}", "{a}-{b}", "{letters}{a}-{b}"])
    items = [
        each
        for kind, nouns in products.items()
        for i, noun in enumerate(nouns)
        for each in _sizes(noun, kind, code, rng, remarks, in_packs=i == 0)
    ]
    for noun, unit in per_measure.items():
        price = Decimal(rng.randint(150, 9500)) / 100
        amounts = (Decimal("0.5"), Decimal(20), Decimal("0.25" if unit == "hr" else "0.5"))
        items += [
            Item(
                order=f"{noun}, {kind}, {BY_MEASURE[unit]}",
                close=f"{kind.capitalize()} {noun.lower()} ({BY_MEASURE[unit]})",
                far=f"{terse(noun)} {terse(kind)}",
                unit=unit,
                price=price if i == 0 else price + Decimal(rng.randint(40, 900)) / 100,
                quantities=amounts,
                family=noun,
                code=_code(code, noun, rng),
            )
            for i, kind in enumerate(["standard", "heavy duty"])
        ]
    return items


def _code(pattern: str, noun: str, rng: Random) -> str:
    letters = "".join(word[0] for word in noun.split()).upper()[:3]
    a, b, n = rng.randint(100, 999), rng.randint(1000, 9999), rng.randint(10_000, 999_999)
    return pattern.format(letters=letters, a=a, b=b, n=n)


def _sizes(
    noun: str, kind: str, code: str, rng: Random, remarks: Iterator[str], in_packs: bool
) -> list[Item]:
    """`in_packs` makes sure a trade has something to confuse with a single piece."""
    sizes, finishes, packs, (cheapest, dearest) = KINDS[kind]
    unit, pack = rng.choice([p for p in packs if p[1] > 1 or not in_packs] or packs)
    packed = {"dozen": ", dozen"}.get(unit, f", {unit} of {pack}") if pack > 1 else ""
    short = f" {pack}/{unit[:2].upper()}" if pack > 1 else ""
    detail = f", {rng.choice(DETAILS)}" if kind in ("part", "metal") and rng.random() < 0.3 else ""
    if not detail and rng.random() < 0.18:
        detail = f", {next(remarks)}"
    ways: list[Callable[[str], str]] = [str, with_marks, with_inch]
    write = rng.choices(ways, [70, 15, 15])[0]
    # Things sold by the pack are the cheaper ones.
    one = cheapest * (dearest / cheapest) ** (rng.random() / (3 if pack > 1 else 1))
    price = Decimal(round(one * 100 / (4 if pack > 1 else 1))) / 100 * pack
    many = ("5", "200", "5") if price < 5 else ("1", "40", "1") if price < 40 else ("1", "10", "1")
    low, high, step = (Decimal(each) for each in many)
    finish, size = rng.choice(finishes), rng.choice(sizes)
    by_size = rng.random() < 0.6
    options = rng.sample(sizes if by_size else finishes, rng.randint(2, 4))
    wording = rng.randint(0, 2)
    items = []
    for option in options:
        size, finish = (option, finish) if by_size else (size, option)
        close = [
            f"{finish.capitalize()} {noun.lower()}, {size}{detail}{packed}",
            f"{noun}, {finish}, {size}{detail}" + (f" ({pack} per {unit})" if pack > 1 else ""),
            f"{size} {finish} {noun.lower()}{packed}{detail}",
        ][wording]
        items.append(
            Item(
                order=f"{noun}, {size}, {finish}{packed}",
                close=write(close[0].upper() + close[1:]),
                far=write(f"{terse(noun)} {terse(size)} {terse(finish)}{short}"),
                unit=unit,
                price=price,
                quantities=(low, high, step),
                family=noun,
                code=_code(code, noun, rng),
                single=f"{noun}, {size}, {finish}" if pack > 1 else "",
                pack=pack,
            )
        )
        if rng.random() < 0.7:  # otherwise the next one costs the same
            price += Decimal(rng.randint(1, 30)) * pack / 100
    return items


@dataclass(frozen=True)
class Words:
    """The words one set uses. The names of places, vendors and products are never shared."""

    starts: list[str]  # the two halves of made-up names, such as "Wick" and "erby"
    ends: list[str]
    streets: list[str]
    towns: list[str]
    # By trade: names for its companies, products by KINDS, and what is sold by the foot or hour.
    trades: dict[str, tuple[list[str], dict[str, list[str]], dict[str, str]]]
    labels: dict[str, list[str]]  # what vendors call each number and date on an invoice
    references: dict[str, list[str]]  # the same for the ones that aren't needed


def trades(words: Words) -> dict[str, list[Item]]:
    remarks = cycle(REMARKS)  # taken in turn, so that every one gets used
    return {
        name: stock(name, products, by_measure, remarks)
        for name, (_, products, by_measure) in words.trades.items()
    }


ENDINGS = ["", "", " Inc", ", Inc.", " LLC", ", LLC", " Co.", " Company", " Ltd", " Corp."]
NUMBERING = [
    *("INV-{n}", "{n}", "INV{n}", "26-{n}", "{n}/26", "I.{n}", "NO-{n}", "{n}-A", "{n:08d}"),
    *("{letters}{n}", "{letters}-{n}", "{letters}/{n}", "INV-2026-{n}", "SI-{n:07d}", "{n}-01"),
    *("{letters}.26.{n}", "B{n}", "R-{n}", "1{n}00"),
]


def sellers(words: Words, layouts: list[Layout], rng: Random) -> list[Seller]:
    """One vendor for each layout given. The first two are unknown and the next two not approved."""
    made: dict[str, Seller] = {}
    names = list(words.trades)
    while len(made) < len(layouts):
        trade = names[len(made) % len(names)]
        core, name, printed = _company(words, rng.choice(words.trades[trade][0]), rng)
        letters = "".join(word[0] for word in name.split() if word[0].isalpha()).upper()[:3]
        if core in made:  # "Oakbury Paint" and "Oakbury Paint LLC" would be hard to tell apart
            continue
        made[core] = Seller(
            name=name,
            prints_as=printed,
            trade=trade,
            layout=layouts[len(made)],
            numbering=rng.choice(NUMBERING).replace("{letters}", letters),
            address=_address(words, rng),
            tax_rate=Decimal(rng.choice(["0", "0", "0.0400", "0.0575", "0.0600", "0.0725"])),
            standing=("unknown", "unknown", "not_approved", "not_approved", "approved")[
                min(len(made), 4)
            ],
        )
    return list(made.values())


def _company(words: Words, line_of_work: str, rng: Random) -> tuple[str, str, str]:
    """A name without its ending, as the company has it on file, and as the vendor prints it."""
    first = rng.choice(words.starts) + rng.choice(words.ends)
    second = rng.choice(words.starts) + rng.choice(words.ends)
    core = rng.choice(
        [
            f"{first} {line_of_work}",
            f"{first} {line_of_work}",
            f"{first} & {second}",
            f"{first} Brothers {line_of_work}",
            f"{first} {line_of_work} of {second}",
            f"{first} & Sons",
            f"{first}'s {line_of_work}",
            f"{first}-{second} {line_of_work}",
            f"{first}",
        ]
    )
    ending = rng.choice(ENDINGS)
    name = core if "Company" in core else core + ending
    printed = name if rng.random() < 0.6 else core
    return core, name, printed.upper() if rng.random() < 0.2 else printed


def _address(words: Words, rng: Random) -> str:
    suite = rng.choice(
        ["", "", "", f", Suite {rng.randint(2, 90)}", f", Unit {rng.choice('ABCD')}"]
    )
    return f"{rng.randint(1, 9900)} {rng.choice(words.streets)}{suite}, {rng.choice(words.towns)}"


FONTS = [("Helvetica", "Helvetica-Bold"), ("Helvetica", "Helvetica-Bold")]
FONTS += [("Times-Roman", "Times-Bold"), ("Courier", "Courier-Bold")]
ACCENTS = ["#1f4e79", "#7a1f3d", "#2f6b3a", "#444444", "#8a4b08", "#255e7e", "#000000", "#5b2c83"]
DATES = ["%b %d, %Y", "%d %B %Y", "%Y-%m-%d", "%B %d, %Y", "%d-%b-%y", "%d %b %Y", "%d-%b-%Y"]
DATES += ["%A, %B %d, %Y", "%Y/%m/%d", "%m/%d/%Y", "%m/%d/%y", "%d.%m.%Y"]
TERMS = [("Net 30", 30), ("Net 15", 15), ("2% 10, net 30", 30), ("Due on receipt", 0)]
TERMS += [("Net 45", 45), ("30 days", 30), ("Net 60", 60), ("COD", 0)]


def style(words: Words, rng: Random) -> Style:
    font, bold = rng.choice(FONTS)
    terms, days = rng.choice(TERMS)
    pick = {name: rng.choice(choices) for name, choices in words.labels.items()}
    kinds = rng.sample(sorted(words.references), rng.randint(3, 6))
    return Style(
        font=font,
        bold=bold,
        accent=rng.choice(ACCENTS),
        date_format=rng.choice(DATES),
        number_label=pick["number"],
        order_label=pick["order"],
        item_label=pick["item"],
        total_label=pick["total"],
        note=pick["note"],
        references=tuple((kind, rng.choice(words.references[kind])) for kind in kinds),
        terms=terms,
        net_days=days,
        item_codes=rng.random() < 0.6,
        ordered_column=rng.random() < 0.3,
        conditions=rng.random() < 0.08,
    )
