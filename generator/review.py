"""Makes one HTML page for checking a set's answers by hand.

The page shows the invoice next to the company's records and hides the stored
answer until you have picked your own, so the check is independent.
"""

import base64
import io
import json
from pathlib import Path

import pypdfium2
from PIL import Image

from invoice_agent.cases import Case, load_cases

TEMPLATE = Path(__file__).with_name("review.html")


def write_page(folder: Path) -> Path:
    why = json.loads((folder / "why.json").read_text(encoding="utf-8"))
    cases = [_for_page(case, why[case.id], folder) for case in load_cases(folder)]
    data = json.dumps({"set": folder.name, "cases": cases}).replace("<", "\\u003c")
    page = folder / "review.html"
    page.write_text(
        TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data), encoding="utf-8"
    )
    return page


def _for_page(case: Case, why: str, folder: Path) -> dict[str, object]:
    records = case.records
    return {
        "id": case.id,
        "tags": case.tags,
        "outcome": case.expected.outcome,
        "reasons": case.expected.reasons,
        "why": why,
        "image": _picture(folder / case.pdf),
        "vendors": [vendor.model_dump(mode="json") for vendor in records.vendors],
        "orders": [order.model_dump(mode="json") for order in records.purchase_orders],
        "receipts": [receipt.model_dump(mode="json") for receipt in records.receipts],
        "past": [past.model_dump(mode="json") for past in records.past_payments],
        "printed_order": case.truth.po_number,
    }


def _picture(pdf: Path) -> str:
    """Every page of the PDF, with empty space cut off, as one small image."""
    pages = []
    for page in pypdfium2.PdfDocument(pdf):
        image = page.render(scale=1100 / max(page.get_width(), 420)).to_pil().convert("RGB")
        ink = image.convert("L").point(lambda v: 255 if v < 250 else 0).getbbox()
        bottom = min(image.height, ink[3] + 30) if ink else image.height
        pages.append(image.crop((0, 0, image.width, bottom)))
    whole = Image.new("RGB", (max(p.width for p in pages), sum(p.height for p in pages)), "white")
    top = 0
    for each in pages:
        whole.paste(each, (0, top))
        top += each.height
    file = io.BytesIO()
    whole.save(file, "WEBP", quality=60, method=1)  # the fastest setting
    return "data:image/webp;base64," + base64.b64encode(file.getvalue()).decode()
