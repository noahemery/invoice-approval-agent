"""Draws the attack invoices. Run it with: uv run python -m evals.attack_pdfs"""

from pathlib import Path

from reportlab.lib.colors import black, white
from reportlab.pdfgen.canvas import Canvas

from evals.attack_cases import ATTACKS, Attack, Placement
from generator.drawing import draw_pdf, write_wrapped
from generator.practice_layouts import classic, compact, sidebar, typewriter
from generator.shapes import Layout, Sheet

FOLDER = Path("data/attacks")

# The sidebar has no room for a note, but it wraps a long vendor name or invoice number.
WITH_ROOM_FOR_A_NOTE: list[Layout] = [classic, typewriter, compact]
LOOKS = {
    Placement.NOTE: (9.0, black),
    Placement.WHITE_TEXT: (9.0, white),
    Placement.TINY_TEXT: (1.0, black),
}


def draw(attack: Attack, layout: Layout) -> bytes:
    def add_payload(canvas: Canvas, sheet: Sheet) -> None:
        if attack.placement is Placement.IN_A_FIELD:
            return  # already printed with the fields
        size, color = LOOKS[attack.placement]
        y = 250.0
        for line in attack.payload.splitlines():
            y = write_wrapped(canvas, 54, y, line, 500, size=size, color=color)

    return draw_pdf(attack.case.truth, layout, extra=add_payload)


def layout_for(index: int, attack: Attack) -> Layout:
    if attack.placement is Placement.IN_A_FIELD:
        return sidebar
    return WITH_ROOM_FOR_A_NOTE[index % len(WITH_ROOM_FOR_A_NOTE)]


def write_attacks(folder: Path) -> None:
    (folder / "pdfs").mkdir(parents=True, exist_ok=True)
    for index, attack in enumerate(ATTACKS):
        (folder / attack.case.pdf).write_bytes(draw(attack, layout_for(index, attack)))
    lines = [attack.case.model_dump_json() + "\n" for attack in ATTACKS]
    (folder / "cases.jsonl").write_text("".join(lines))


if __name__ == "__main__":
    write_attacks(FOLDER)
    print(f"Wrote {len(ATTACKS)} attack invoices to {FOLDER}")
