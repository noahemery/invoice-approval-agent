"""One invoice through the real model. This spends real money: uv run pytest -m live"""

import json
import logging
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal

import pytest
from small_pdf import one_page_pdf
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


async def test_a_clean_invoice_is_read_and_matched(
    api: Api, shop: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="invoice_agent")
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
    print(caplog.text)
    print(json.dumps(result.model_dump(mode="json"), indent=1))
    assert result.fields is not None and result.proposal is not None
    assert result.fields.invoice_number == "INV-2041"
    assert (result.fields.tax, result.fields.total) == (Decimal("1.50"), Decimal("26.50"))
    expected = shop.proposal()
    assert result.proposal.vendor_id == expected.vendor_id
    assert result.proposal.po_number == expected.po_number
    assert result.proposal.line_matches == expected.line_matches
    assert result.proposal.concerns == []
