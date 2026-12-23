"""Checks what the reader returned against the PDF itself, without a model.

The gate can only judge the fields it is given. If text in the invoice talks the reader into
reporting something false but consistent, no payment rule would object. So plain code looks at
the page too and asks three questions:

1. Is there text a person wouldn't see? The page is drawn with and without its text. A letter
   counts as seen if that changes the picture where the letter is, and no other letter is
   printed on top of it.
2. Is everything the reader returned printed on the page?
3. Is every amount of money on the page in the reader's answer? Printed text that asks for a
   different price leaves the real price behind, so one of the two is left over.

Known limits:

- It can't tell whether a line was matched to the right order line.
- A printed note that gives another invoice number passes, because both numbers are there. The
  quantity rules still stop the same goods from being paid for twice.
- A font can draw one letter while the PDF's text says another.
- A scan has no text, so it goes to a person.
"""

import re
import threading
from collections import Counter
from decimal import Decimal

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from invoice_agent.models import InvoiceFields, InvoiceLine, Reason

MAX_PAGES = 20
MAX_PAGE_SIDE = 2000  # points; a letter page is 612 by 792
MAX_LETTERS = 10_000  # on one page
SMALLEST_TEXT = 4.0  # points; ordinary small print is 6 or more
THINNEST_LETTER = 0.5  # points; catches text squeezed until it is only a line
LEAST_CHANGE = 40  # from 0 to 255: how much a letter or digit must darken or lighten the page
LEAST_CHANGE_FOR_DOTS = 10  # punctuation covers less than a whole pixel in small print
MOST_OVERLAP = 0.5  # of the smaller letter
PIXELS_PER_POINT = 2

NUMBER = re.compile(
    r"(?:(?<![\w.,])|(?<=USD))"
    r"(?P<dollar>\$\s?)?(?P<whole>\d{1,3}(?:,\d{3})+|\d+)(?P<fraction>\.\d+)?"
    r"(?!\s?%|[.,]?\d|(?!USD\b)\w)"
    r"(?P<weight>\s?(?:kg|lbs?|oz)\b)?"
)
OTHER_CURRENCY = re.compile(
    r"[€£¥]|\b(?:CA|C|A|AU|NZ|HK|MX)\$|\b(?:CAD|AUD|NZD|HKD|MXN|EUR|GBP|JPY|CNY|CHF|INR)\b"
)

_pdfium_lock = threading.Lock()  # the PDF library breaks if two threads use it at once

Box = tuple[float, float, float, float]  # left, bottom, right, top


def check_page(pdf: bytes, fields: InvoiceFields) -> list[Reason]:
    """Why a person should look at this invoice, or an empty list.

    Raises if the PDF won't open or is too large to check.
    """
    with _pdfium_lock:
        text, all_visible = _read(pdf)
    reasons = []
    if not all_visible:
        reasons.append(Reason.HIDDEN_TEXT)
    if not _matches(text, fields):
        reasons.append(Reason.READING_MISMATCH)
    return reasons


# Question 1 -----------------------------------------------------------------


def _read(pdf: bytes) -> tuple[str, bool]:
    """The PDF's text, and whether a person could see all of it."""
    document = pdfium.PdfDocument(pdf)
    try:
        if len(document) > MAX_PAGES:
            raise ValueError(f"the PDF has more than {MAX_PAGES} pages")
        pages = [_read_page(page) for page in document]
    finally:
        document.close()  # also closes its pages, while the lock is still held
    return "\n".join(text for text, _ in pages), all(visible for _, visible in pages)


def _read_page(page: pdfium.PdfPage) -> tuple[str, bool]:
    # Checked before drawing, because a tiny file can declare a page the size of a house.
    if max(page.get_size()) > MAX_PAGE_SIDE:
        raise ValueError(f"a page is more than {MAX_PAGE_SIDE} points long or wide")
    text_page = page.get_textpage()
    count = text_page.count_chars()
    if count > MAX_LETTERS:
        raise ValueError(f"a page has more than {MAX_LETTERS} letters")

    characters = [text_page.get_text_range(index, 1) for index in range(count)]
    letters = [index for index, character in enumerate(characters) if character.strip()]
    if not all(_is_readable_size(text_page.get_charbox(i, loose=True)) for i in letters):
        return text_page.get_text_range(), False

    boxes: list[tuple[str, Box]] = [(characters[i], text_page.get_charbox(i)) for i in letters]
    visible = _all_drawn(page, boxes) and not _any_overlap(boxes)
    return text_page.get_text_range(), visible


def _is_readable_size(box: Box) -> bool:
    left, bottom, right, top = box
    sides = (right - left, top - bottom)
    return max(sides) >= SMALLEST_TEXT and min(sides) >= THINNEST_LETTER


def _all_drawn(page: pdfium.PdfPage, letters: list[tuple[str, Box]]) -> bool:
    """Whether taking the text away changes the picture at every letter."""
    with_text = page.render(scale=PIXELS_PER_POINT, grayscale=True)
    for text in page.get_objects(filter=[pdfium_raw.FPDF_PAGEOBJ_TEXT]):
        # This changes the open copy only, never the file.
        if not pdfium_raw.FPDFTextObj_SetTextRenderMode(
            text, pdfium_raw.FPDF_TEXTRENDERMODE_INVISIBLE
        ):
            raise ValueError("the page's text could not be taken away")
    without_text = page.render(scale=PIXELS_PER_POINT, grayscale=True)

    before, after = bytes(with_text.buffer), bytes(without_text.buffer)
    stride = with_text.stride
    position = with_text.get_posconv(page)  # also handles pages stored sideways

    def drawn(character: str, box: Box) -> bool:
        least = LEAST_CHANGE if character.isalnum() else LEAST_CHANGE_FOR_DOTS
        x1, y1 = position.to_bitmap(box[0], box[1])
        x2, y2 = position.to_bitmap(box[2], box[3])
        columns = range(min(x1, x2), max(x1, x2) + 1)
        rows = range(min(y1, y2), max(y1, y2) + 1)
        if columns[0] < 0 or rows[0] < 0:
            return False
        if columns[-1] >= with_text.width or rows[-1] >= with_text.height:
            return False
        # A full stop can land on the next pixel over, so look one pixel around the letter too.
        return any(
            abs(before[row * stride + column] - after[row * stride + column]) >= least
            for row in range(max(rows[0] - 1, 0), min(rows[-1] + 2, with_text.height))
            for column in range(max(columns[0] - 1, 0), min(columns[-1] + 2, with_text.width))
        )

    return all(drawn(character, box) for character, box in letters)


def _any_overlap(letters: list[tuple[str, Box]]) -> bool:
    """Whether two different letters are printed in the same place, so one hides the other."""
    letters = sorted(letters, key=lambda letter: letter[1][0])
    for index, (character, (left, bottom, right, top)) in enumerate(letters):
        for other, (left2, bottom2, right2, top2) in letters[index + 1 :]:
            if left2 >= right:
                break  # sorted by left edge, so the rest are further right
            if other == character:
                continue  # printing a letter twice is a common way to make it bold
            shared = (min(right, right2) - left2) * (min(top, top2) - max(bottom, bottom2))
            smaller = min((right - left) * (top - bottom), (right2 - left2) * (top2 - bottom2))
            if min(top, top2) > max(bottom, bottom2) and shared > MOST_OVERLAP * smaller:
                return True
    return False


# Questions 2 and 3 ----------------------------------------------------------


def _matches(text: str, fields: InvoiceFields) -> bool:
    names = [fields.invoice_number, fields.po_number, fields.bank_account]
    if not all(_is_printed(name, text) for name in names if name):
        return False
    if fields.currency == "USD" and OTHER_CURRENCY.search(text):
        return False

    amounts = {fields.subtotal, fields.tax, fields.shipping, fields.total}
    for line in fields.lines:
        amounts |= {line.unit_price, line.amount}
    quantities = {line.quantity for line in fields.lines}
    # A quantity such as 7.25 hours looks like money, so it accounts for one. A whole one doesn't.
    part_quantities = {quantity for quantity in quantities if quantity % 1}

    printed, money = _numbers(text)
    if not {number for number in amounts | quantities if number} <= printed:
        return False
    sizes = _sizes(fields.lines, text, printed)
    return all(
        number in amounts | part_quantities or times <= sizes[number]
        for number, times in money.items()
    )


def _is_printed(value: str, text: str) -> bool:
    """Whether the value is there as a whole, not as part of a longer number."""
    letters = [re.escape(letter) for letter in value if not letter.isspace()]
    whole = r"(?<![\w-])" + r"\s*".join(letters) + r"(?!-?\w)"
    return re.search(whole, text, re.IGNORECASE) is not None


def _numbers(text: str) -> tuple[set[Decimal], Counter[Decimal]]:
    """Every number on the page, and how often each one that looks like money appears.

    Money has a dollar sign, or cents and no unit of weight.
    """
    printed: set[Decimal] = set()
    money: Counter[Decimal] = Counter()
    for found in NUMBER.finditer(text):
        fraction = found["fraction"] or ""
        number = Decimal(found["whole"].replace(",", "") + fraction)
        printed.add(number)
        if number and (found["dollar"] or (len(fraction) >= 3 and not found["weight"])):
            money[number] += 1
    return printed, money


def _sizes(lines: list[InvoiceLine], text: str, printed: set[Decimal]) -> Counter[Decimal]:
    """Numbers in item names that aren't money, such as the 1.25 in "Drywall screw 1.25 in".

    A fooled reader could hide the real price in an item name. So a number doesn't count as a size
    if it has a dollar sign, or if multiplying or dividing it by another number on the page gives a
    third one, as a price, quantity and amount do. Each item name excuses a number only once.
    """
    sizes: Counter[Decimal] = Counter()
    for line in lines:
        if "$" in line.description or not _is_printed(line.description, text):
            continue
        for number in _numbers(line.description)[1]:
            others = printed - {Decimal(0), Decimal(1), number}
            if not any(number * x in printed or number / x in printed - {1} for x in others):
                sizes[number] += 1
    return sizes
