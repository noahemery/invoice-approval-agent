"""Writes a test set to disk, and swaps in the invoices made by hand."""

import json
from pathlib import Path

import pypdfium2

from generator.build import Built, build
from generator.drawing import draw_pdf, money, quantity
from generator.shapes import Catalog
from invoice_agent.cases import Case
from invoice_agent.models import Decision, InvoiceFields, Reason, Shape

DATA = Path("data")


class HandMade(Shape):
    """What Noah fills in for an invoice made by hand: hand/<id>.json, next to hand/<id>.pdf."""

    truth: InvoiceFields
    reasons: list[Reason]  # empty means it should be paid
    why: str


def write_set(catalog: Catalog, folder: Path) -> None:
    """Write cases.jsonl, why.json and every PDF. Hand-made invoices replace their stand-ins."""
    pdfs = folder / "pdfs"
    pdfs.mkdir(parents=True, exist_ok=True)
    for old in pdfs.glob("*.pdf"):
        old.unlink()
    cases, reasons_why = [], {}
    for built in build(catalog):
        case, why, pdf = _with_hand_made(built, folder / "hand")
        (folder / case.pdf).write_bytes(pdf)
        cases.append(case)
        reasons_why[case.id] = why
    lines = [case.model_dump_json() + "\n" for case in cases]
    (folder / "cases.jsonl").write_text("".join(lines), encoding="utf-8")
    (folder / "why.json").write_text(
        json.dumps(reasons_why, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def _with_hand_made(built: Built, hand: Path) -> tuple[Case, str, bytes]:
    case, sheet = built.case, built.sheet
    answer, pdf = hand / f"{case.id}.json", hand / f"{case.id}.pdf"
    if "stand-in" in case.tags and answer.exists() and pdf.exists():
        made = HandMade.model_validate_json(answer.read_text(encoding="utf-8"))
        expected = Decision.from_reasons(made.reasons)
        order = case.pays_order or case.truth.po_number  # it bills the same order
        changes = {
            "truth": made.truth,
            "expected": expected,
            "tags": ["hand-made"],
            "made_by": "hand",
            # Its lines can come in any order, so the stand-in's numbering doesn't hold.
            "right_lines": None,
            "pays_order": None if made.reasons or made.truth.po_number else order,
        }
        return Case.model_validate(case.model_dump() | changes), made.why, pdf.read_bytes()
    drawn = draw_pdf(
        sheet.fields,
        built.seller.layout,
        units=sheet.units,
        address=sheet.address,
        style=sheet.style,
        extras=sheet.extras,
    )
    return case, built.why, drawn


def start_hand_made(catalog: Catalog, folder: Path, case_id: str) -> Path:
    """Write a starting hand/<id>.json that holds the stand-in's answer."""
    stand_ins = {b.case.id: b for b in build(catalog) if "stand-in" in b.case.tags}
    if case_id not in stand_ins:
        raise ValueError(f"{case_id} isn't a stand-in. Pick one of {', '.join(stand_ins)}.")
    built = stand_ins[case_id]
    path = folder / "hand" / f"{case_id}.json"
    if path.exists():
        raise ValueError(f"{path} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    made = HandMade(truth=built.case.truth, reasons=built.case.expected.reasons, why=built.why)
    path.write_text(made.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def missing_from_pdf(pdf: Path, fields: InvoiceFields) -> list[str]:
    """Values in the answer that can't be found in the PDF's text."""
    pages = pypdfium2.PdfDocument(pdf)
    text = _squash("".join(page.get_textpage().get_text_range() for page in pages))
    wanted = [fields.vendor_name, fields.invoice_number, money(fields.total, "")]
    wanted += [fields.po_number or "", fields.bank_account or "", money(fields.subtotal, "")]
    wanted += [money(charge, "") for charge in (fields.tax, fields.shipping) if charge]
    for line in fields.lines:
        wanted += [line.description, quantity(line.quantity), money(line.amount, "")]
        wanted.append(f"{line.unit_price.normalize():f}")
    return [value for value in wanted if _squash(value) not in text]


def _squash(text: str) -> str:
    """Drop spaces and thousands commas, because wrapping and number styles vary."""
    return "".join(text.split()).replace(",", "").replace("\ufffe", "-")
