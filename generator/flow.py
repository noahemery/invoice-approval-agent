"""What the newer invoice designs share: drawing from the top of the page down."""

from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from generator.drawing import GREY, day, next_page, page_number, write, write_wrapped
from generator.shapes import Sheet


class Flow:
    """One invoice being drawn. `y` is where the next thing goes."""

    def __init__(
        self,
        canvas: Canvas,
        sheet: Sheet,
        page: tuple[float, float] = letter,
        margin: float = 54,
        size: float = 9,
    ) -> None:
        self.canvas, self.sheet, self.page, self.size = canvas, sheet, page, size
        self.fields, self.extras, self.style = sheet.fields, sheet.extras, sheet.style
        self.left, self.right = margin, page[0] - margin
        self.y = page[1] - 50
        self.step = size + 4
        self.accent = HexColor(self.style.accent)
        self.turn = next_page(canvas, sheet, self.finish, page, margin)
        canvas.setPageSize(page)

    def text(self, x: float, y: float, text: str, bold: bool = False, **more: Any) -> None:
        font = self.style.bold if bold else self.style.font
        write(self.canvas, x, y, text, font, **self.sized(more))

    def wrapped(
        self, x: float, y: float, text: str, width: float, bold: bool = False, **more: Any
    ) -> float:
        font = self.style.bold if bold else self.style.font
        return write_wrapped(self.canvas, x, y, text, width, font, **self.sized(more))

    def sized(self, more: dict[str, Any]) -> dict[str, Any]:
        return {"size": self.size} | more

    def width(self, text: str, bold: bool = False, size: float = 0) -> float:
        return stringWidth(text, self.style.bold if bold else self.style.font, size or self.size)

    def fitting(self, text: str, room: float, most: float = 15) -> float:
        """The largest size up to `most` at which bold text fits on one line."""
        return min(most, most * room / (self.width(text, True, most) or 1))

    def rule(self, y: float, thick: float = 0.5, color: Any = None) -> None:
        self.canvas.setStrokeColor(color or self.accent)
        self.canvas.setLineWidth(thick)
        self.canvas.line(self.left, y, self.right, y)

    def need(self, height: float, floor: float = 90) -> None:
        """Start another page unless this much still fits above `floor`."""
        if self.y - height < floor:
            self.y = self.turn()

    def main_facts(self, date_label: str) -> list[tuple[str, str]]:
        """Invoice number, date and order number."""
        facts = [(self.style.number_label, self.fields.invoice_number)]
        facts.append((date_label, day(self.sheet)))
        if self.fields.po_number:
            facts.append((self.style.order_label, self.fields.po_number))
        return facts

    def foot(self, *texts: str, y: float = 44) -> None:
        """Small print at the bottom, one line each, skipping what is empty."""
        for text in reversed([text for text in texts if text]):
            self.text(self.left, y, text, size=8, color=GREY)
            y += 11

    def finish(self) -> None:
        page_number(self.canvas, self.sheet, self.right, 30, self.style.font)
