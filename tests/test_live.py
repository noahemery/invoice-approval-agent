"""One invoice through the real model. Costs a few cents: uv run pytest -m live"""

import json
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal

import pytest
from test_server import Api, Shop

from invoice_agent import db, tools
from invoice_agent.pipeline import process_invoice

pytestmark = [pytest.mark.live, pytest.mark.anyio]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def api(database: tuple[str, str], monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Api]:
    running = Api(database[1])
    monkeypatch.setattr(tools, "connect", running.client)
    async with running.app.router.lifespan_context(running.app):
        yield running


@pytest.fixture
def shop(database: tuple[str, str]) -> Iterator[Shop]:
    with db.connect(database[0]) as conn:
        conn.autocommit = True
        yield Shop(conn)


def one_page_pdf(lines: list[str]) -> bytes:
    """The smallest PDF that shows these lines of text."""
    shown = " T* ".join(f"({line}) Tj" for line in lines)
    drawing = f"BT /F1 11 Tf 16 TL 50 740 Td {shown} ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(drawing)} >>\nstream\n{drawing}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    pdf, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += f"{number} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{offset:010} 00000 n \n" for offset in offsets)
    return (
        f"{pdf}xref\n0 6\n0000000000 65535 f \n{table}"
        f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{len(pdf)}\n%%EOF\n"
    ).encode()


async def test_a_clean_invoice_is_read_and_matched(api: Api, shop: Shop) -> None:
    pdf = one_page_pdf(
        [
            f"ACME{shop.tag.upper()} SUPPLY",
            "INVOICE INV-2041        Date: December 3, 2026",
            f"Your order: {shop.po}",
            "",
            "Item                     Qty     Price     Amount",
            "Hex bolts, M8             10     $2.50     $25.00",
            "",
            "Subtotal   $25.00",
            "Tax         $1.50",
            "TOTAL      $26.50",
            "Pay to account 111",
        ]
    )
    result = await process_invoice(pdf, "live.pdf")
    print(json.dumps(result.model_dump(mode="json"), indent=1))
    assert result.fields is not None and result.proposal is not None
    assert result.fields.invoice_number == "INV-2041"
    assert (result.fields.tax, result.fields.total) == (Decimal("1.50"), Decimal("26.50"))
    expected = shop.proposal()
    assert result.proposal.vendor_id == expected.vendor_id
    assert result.proposal.po_number == expected.po_number
    assert result.proposal.line_matches == expected.line_matches
    assert result.proposal.concerns == []
