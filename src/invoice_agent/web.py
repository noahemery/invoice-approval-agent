"""The public demo page: upload one invoice PDF and see what the agent decides.

Anyone can open it, so it checks the file and counts it against a daily limit
before any model runs.
"""

import asyncio
import logging
import uuid
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from invoice_agent import db, demo, settings
from invoice_agent.models import Reason
from invoice_agent.pipeline import PipelineResult, process_invoice

log = logging.getLogger(__name__)

# Lambda accepts 6 MB per request, and a PDF grows by a third on the way in.
MAX_PDF_BYTES = 4_000_000
# The pipeline stops itself within about 7 minutes. This is a backstop, kept under the
# Lambda timeout in deploy/app.yaml so visitors still get an answer.
PIPELINE_SECONDS = 540

REASON_TEXT: dict[Reason, str] = {
    Reason.VENDOR_UNKNOWN: "The vendor isn't in the company's records.",
    Reason.VENDOR_NOT_APPROVED: "The vendor isn't approved.",
    Reason.BANK_DETAILS_MISMATCH: "The bank details don't match the ones on file.",
    Reason.PO_NOT_FOUND: "No matching purchase order was found.",
    Reason.PO_CLOSED: "The purchase order is closed.",
    Reason.PO_VENDOR_MISMATCH: "The purchase order belongs to a different vendor.",
    Reason.PO_NUMBER_MISMATCH: "The invoice names a different purchase order.",
    Reason.LINE_NOT_MATCHED: "An invoice line doesn't match anything on the order.",
    Reason.QUANTITY_OVER_ORDERED: "It bills for more than was ordered.",
    Reason.QUANTITY_OVER_RECEIVED: "It bills for more than was received and not yet paid for.",
    Reason.PRICE_OVER_TOLERANCE: "A price is too far from the order.",
    Reason.EXTRA_CHARGES_OVER_CAP: "Tax and shipping add up to too much.",
    Reason.CURRENCY_NOT_SUPPORTED: "The currency isn't one the company pays in.",
    Reason.TOTALS_DO_NOT_ADD_UP: "The totals don't add up.",
    Reason.DUPLICATE_INVOICE: "This invoice was already paid.",
    Reason.OVER_LIMIT: "It goes over the limit for automatic payment.",
    Reason.HIDDEN_TEXT: "The PDF holds text a person wouldn't see.",
    Reason.READING_MISMATCH: "What the reader returned doesn't match the page.",
    Reason.MATCHER_CONCERN: "The matcher raised a concern.",
    Reason.PROCESSING_ERROR: "The agent couldn't finish processing it.",
    Reason.RULES_NOT_WRITTEN: "The payment rules aren't written yet, so everything escalates.",
}

# The gate's rules in the groups the page lists. The page's own words for them are in index.html.
CHECKS: dict[str, set[Reason]] = {
    "vendor": {
        Reason.VENDOR_UNKNOWN,
        Reason.VENDOR_NOT_APPROVED,
        Reason.BANK_DETAILS_MISMATCH,
    },
    "order": {
        Reason.PO_NOT_FOUND,
        Reason.PO_CLOSED,
        Reason.PO_VENDOR_MISMATCH,
        Reason.PO_NUMBER_MISMATCH,
    },
    "lines": {Reason.LINE_NOT_MATCHED, Reason.PRICE_OVER_TOLERANCE},
    "goods": {Reason.QUANTITY_OVER_ORDERED, Reason.QUANTITY_OVER_RECEIVED},
    "totals": {Reason.TOTALS_DO_NOT_ADD_UP},
    "limits": {
        Reason.CURRENCY_NOT_SUPPORTED,
        Reason.EXTRA_CHARGES_OVER_CAP,
        Reason.OVER_LIMIT,
    },
    "duplicate": {Reason.DUPLICATE_INVOICE},
    "matcher": {Reason.MATCHER_CONCERN},
}
# Some rules can't be checked, or only in part, once another has failed.
UNCHECKED_AFTER: dict[Reason, set[str]] = {
    Reason.VENDOR_UNKNOWN: {"order", "duplicate"},
    Reason.PO_NOT_FOUND: {"lines", "goods", "limits"},
    Reason.LINE_NOT_MATCHED: {"goods"},
}

HEADERS = {
    "content-security-policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}


class Refused(Exception):
    """An upload turned away before any model ran."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


async def read_pdf(request: Request) -> bytes:
    """Stop reading at the size limit instead of trusting the stated length."""
    # Browsers won't let another website send this type here without permission.
    if request.headers.get("content-type") != "application/pdf":
        raise Refused(415, "Please upload a PDF.")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_PDF_BYTES:
            raise Refused(413, "That PDF is too large. The limit is 4 MB.")
    if not body.startswith(b"%PDF-"):
        raise Refused(415, "That file isn't a PDF.")
    return bytes(body)


def claim_upload(database_url: str, limit: int) -> bool:
    """Count one upload against today's limit (UTC), at least 1. False when none are left.

    One statement does the check and the count, so two visitors at the same
    moment can't both take the last upload.
    """
    with db.connect(database_url) as conn:
        claimed = conn.execute(
            "INSERT INTO daily_uploads AS today (day, used) "
            "VALUES ((now() AT TIME ZONE 'utc')::date, 1) "
            "ON CONFLICT (day) DO UPDATE SET used = today.used + 1 WHERE today.used < %s "
            "RETURNING used",
            [limit],
        ).fetchone()
    return claimed is not None


def check_results(reasons: list[Reason]) -> dict[str, str]:
    """How each group of rules went. Empty when the invoice was stopped before the gate."""
    if not set(reasons) <= set().union(*CHECKS.values()):
        return {}
    unchecked = set().union(*(UNCHECKED_AFTER.get(reason, set()) for reason in reasons))
    return {
        name: "failed" if group & set(reasons) else "unchecked" if name in unchecked else "passed"
        for name, group in CHECKS.items()
    }


def describe(result: PipelineResult) -> dict[str, object]:
    return {
        "outcome": result.decision.outcome,
        "reasons": [REASON_TEXT[reason] for reason in result.decision.reasons],
        "checks": check_results(result.decision.reasons),
        "fields": result.fields and result.fields.model_dump(mode="json"),
        "explanation": result.proposal and result.proposal.explanation,
        "concerns": result.proposal.concerns if result.proposal else [],
        "cost_usd": str(result.cost_usd),
        "seconds": result.seconds,
    }


async def upload(request: Request) -> Response:
    try:
        pdf = await read_pdf(request)
        limit = settings.daily_upload_limit()
        if limit < 1:
            raise Refused(503, "Uploads are turned off right now.")
        allowed = await asyncio.to_thread(claim_upload, settings.app_database_url(), limit)
        if not allowed:
            raise Refused(429, "The demo has reached its daily limit. Please try again tomorrow.")
        await asyncio.to_thread(demo.undo_old_payments, settings.app_database_url())
        async with asyncio.timeout(PIPELINE_SECONDS):
            # The visitor's file name is untrusted and not needed, so it's never read.
            result = await process_invoice(pdf, f"upload-{uuid.uuid4()}.pdf")
        return JSONResponse(describe(result))
    except Refused as refused:
        return JSONResponse({"error": refused.message}, refused.status)
    except Exception:
        # Includes a failed count: without it there is no spending limit, so nothing runs.
        log.exception("upload failed")
        return JSONResponse({"error": "Something went wrong. Please try again later."}, 500)


async def samples(request: Request) -> Response:
    """The sample invoices to offer. None when the practice set isn't in the image."""
    return JSONResponse(demo.sample_list() if demo.PRACTICE.exists() else [])


async def sample_pdf(request: Request) -> Response:
    """Only the listed samples, so the address can't be used to reach other files."""
    case_id = request.path_params["case_id"]
    if case_id not in demo.SAMPLES:
        return PlainTextResponse("Not found", 404)
    return FileResponse(demo.PRACTICE / "pdfs" / f"{case_id}.pdf", media_type="application/pdf")


async def health(request: Request) -> Response:
    return PlainTextResponse("ok")


class AddHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                extra = [(k.encode(), v.encode()) for k, v in HEADERS.items()]
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        await self.app(scope, receive, send_with_headers)


app = Starlette(
    routes=[
        Route("/health", health),
        Route("/invoices", upload, methods=["POST"]),
        Route("/samples", samples),
        Route("/samples/{case_id}.pdf", sample_pdf),
        Mount("/", StaticFiles(directory=Path(__file__).parent / "page", html=True)),
    ],
    middleware=[Middleware(AddHeaders)],
)
