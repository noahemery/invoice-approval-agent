"""Draw the pictures of the sample invoices that the demo page shows.

Run `uv run python -m generator.previews` after the practice set or the list of samples changes.
"""

from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from invoice_agent import demo, web

FOLDER = Path(web.__file__).parent / "page" / "previews"
PIXELS_PER_POINT = 2
SHOWN = 510  # points from the top; below that, a sample has nothing but its footer


def draw(case_id: str) -> Image.Image:
    """The top of the sample's first page."""
    document = pdfium.PdfDocument(demo.PRACTICE / "pdfs" / f"{case_id}.pdf")
    try:
        page: Image.Image = document[0].render(scale=PIXELS_PER_POINT).to_pil().convert("RGB")
    finally:
        document.close()
    return page.crop((0, 0, page.width, SHOWN * PIXELS_PER_POINT))


def main() -> None:
    FOLDER.mkdir(exist_ok=True)
    for old in FOLDER.glob("*.webp"):
        old.unlink()
    for case_id in demo.SAMPLES:
        draw(case_id).save(FOLDER / f"{case_id}.webp", quality=82, method=6)
    print(f"Wrote {len(demo.SAMPLES)} pictures to {FOLDER}")


if __name__ == "__main__":
    main()
