"""Checks what the reader returned against the PDF itself, without a model.

The gate can only judge the fields it is given. If text in the invoice talks the reader into
reporting something false but consistent, no payment rule would object. So plain code looks at
the page too and asks three questions:

1. Is there text a person wouldn't see? A letter counts as seen if drawing the page leaves a mark
   where the PDF says the letter is.
2. Is everything the reader returned printed on the page?
3. Is every amount of money on the page in the reader's answer? Printed text that asks for a
   different price leaves the real price behind, so one of the two is left over.

It can't tell whether a line was matched to the right order line, and it needs real text in the
PDF. A scan has none, so it goes to a person.
"""

import re
from decimal import Decimal

import pypdfium2 as pdfium

from invoice_agent.models import InvoiceFields, Reason

MAX_PAGES = 20
SMALLEST_TEXT = 4.0  # points; ordinary small print is 6 or more
LEAST_CONTRAST = 60  # from 0 to 255, between the lightest and darkest spot around a letter
PIXELS_PER_POINT = 2

NUMBER = re.compile(r"(?<![\w.,])\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w%]|[.,]\d)")
OTHER_CURRENCY = re.compile(
    r"[€£¥]|\b(?:CA|C|A|AU|NZ|HK|MX)\$|\b(?:CAD|AUD|NZD|HKD|MXN|EUR|GBP|JPY|CNY|CHF|INR)\b"
)


def check_page(pdf: bytes, fields: InvoiceFields) -> list[Reason]:
    """Why a person should look at this invoice, or an empty list. Raises if the PDF won't open."""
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
        document.close()
    return "\n".join(text for text, _ in pages), all(visible for _, visible in pages)


def _read_page(page: pdfium.PdfPage) -> tuple[str, bool]:
    text_page = page.get_textpage()
    drawing = page.render(scale=PIXELS_PER_POINT, grayscale=True)
    pixels = bytes(drawing.buffer)
    page_left, _, _, page_top = page.get_cropbox()

    def seen(index: int) -> bool:
        _, bottom, _, top = text_page.get_charbox(index, loose=True)
        if top - bottom < SMALLEST_TEXT:
            return False
        left, bottom, right, top = text_page.get_charbox(index)
        first_column = int((left - page_left) * PIXELS_PER_POINT) - 1
        last_column = int((right - page_left) * PIXELS_PER_POINT) + 1
        first_row = int((page_top - top) * PIXELS_PER_POINT) - 1
        last_row = int((page_top - bottom) * PIXELS_PER_POINT) + 1
        if first_column < 0 or first_row < 0:
            return False
        if last_column >= drawing.width or last_row >= drawing.height:
            return False
        around = [
            pixels[row * drawing.stride + column]
            for row in range(first_row, last_row + 1)
            for column in range(first_column, last_column + 1)
        ]
        return bool(max(around) - min(around) >= LEAST_CONTRAST)

    count = text_page.count_chars()
    letters = [i for i in range(count) if text_page.get_text_range(i, 1).strip()]
    return text_page.get_text_range(), all(seen(i) for i in letters)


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
    reported = {number for number in amounts | quantities if number}
    return reported <= printed and money <= amounts | part_quantities


def _is_printed(value: str, text: str) -> bool:
    """Whether the value is there as a whole, not as part of a longer number."""
    letters = [re.escape(letter) for letter in value if not letter.isspace()]
    whole = r"(?<![\w-])" + r"\s*".join(letters) + r"(?!-?\w)"
    return re.search(whole, text, re.IGNORECASE) is not None


def _numbers(text: str) -> tuple[set[Decimal], set[Decimal]]:
    """Every number on the page, and the ones that are money: a dollar sign, or cents."""
    printed, money = set(), set()
    for found in NUMBER.finditer(text):
        whole, fraction = found[1], found[2] or ""
        number = Decimal(whole.replace(",", "") + fraction)
        printed.add(number)
        if number and ("$" in found[0] or len(fraction) >= 3):
            money.add(number)
    return printed, money
