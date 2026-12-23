"""Takes one invoice from PDF to decision.

Models read and match. Plain code checks the reading against the page, and the
gate, behind the MCP server, decides. When any step fails, the invoice goes to
a person.
"""

import asyncio
import logging
import time
from decimal import Decimal

from anthropic import AsyncAnthropic
from pydantic import ValidationError

from invoice_agent import tools
from invoice_agent.access import Caller
from invoice_agent.llm import Claude, ModelError
from invoice_agent.matcher import match_invoice
from invoice_agent.models import Decision, InvoiceFields, Proposal, Reason, Shape
from invoice_agent.page_check import check_page
from invoice_agent.reader import read_invoice

logger = logging.getLogger(__name__)

REQUEST_SECONDS = 60  # one request to Claude
# Together these stay under the 300 seconds the evaluation waits for one invoice.
STEP_SECONDS = 100  # all of reading, or all of matching
CHECK_SECONDS = 20


class PipelineResult(Shape):
    invoice_id: int | None  # null when the invoice was never saved
    fields: InvoiceFields | None  # null when reading failed
    proposal: Proposal | None  # null when matching failed
    decision: Decision
    cost_usd: Decimal
    seconds: float
    # Why the model gave no answer: "reader_declined", or the API's stop reason, such as "refusal".
    # Null for any other failure. The reader stopped if fields is null, otherwise the matcher.
    stopped_by: str | None = None


async def process_invoice(pdf: bytes, source_file: str) -> PipelineResult:
    """Read, match, then let the gate decide. Any failure escalates instead of raising."""
    started = time.monotonic()
    invoice_id: int | None = None
    proposal: Proposal | None = None
    decision = Decision.from_reasons([Reason.PROCESSING_ERROR])

    async with new_client() as client:
        claude = Claude(client)
        fields = await _read(claude, pdf)
        problems = await _check(pdf, fields)
        try:
            invoice_id = await _save_invoice(source_file, fields)
            if fields and not problems:
                proposal = await _match(claude, invoice_id, fields)
                problems = [] if proposal else [Reason.PROCESSING_ERROR]
            decision = await _decide(invoice_id, problems)
        except Exception as error:
            _log_failure("saving or deciding", error)

    return PipelineResult(
        invoice_id=invoice_id,
        fields=fields,
        proposal=proposal,
        decision=decision,
        cost_usd=claude.cost_usd,
        seconds=time.monotonic() - started,
        stopped_by=claude.stopped_by,
    )


def new_client() -> AsyncAnthropic:
    """No automatic retries: a call that timed out may still be charged without us knowing.

    The first failed call ends the invoice instead, so nothing more is spent on it.
    """
    return AsyncAnthropic(timeout=REQUEST_SECONDS, max_retries=0)


async def _read(claude: Claude, pdf: bytes) -> InvoiceFields | None:
    try:
        async with asyncio.timeout(STEP_SECONDS):
            return await read_invoice(claude, pdf)
    except Exception as error:
        _log_failure("reading", error)
        return None


async def _check(pdf: bytes, fields: InvoiceFields | None) -> list[Reason]:
    """Compare the reading with the page itself, in case the document fooled the reader."""
    if fields is None:
        return [Reason.PROCESSING_ERROR]
    try:
        async with asyncio.timeout(CHECK_SECONDS):
            return await asyncio.to_thread(check_page, pdf, fields)
    except Exception as error:
        _log_failure("checking the page", error)
        return [Reason.PROCESSING_ERROR]


async def _save_invoice(source_file: str, fields: InvoiceFields | None) -> int:
    body = fields.model_dump(mode="json") if fields else None
    async with tools.connect(Caller.INTAKE) as client:
        saved = await tools.call(
            client, "save_invoice", {"source_file": source_file, "fields": body}
        )
    return int(saved["invoice_id"])


async def _match(claude: Claude, invoice_id: int, fields: InvoiceFields) -> Proposal | None:
    try:
        async with asyncio.timeout(STEP_SECONDS), tools.connect(Caller.MATCHER) as client:
            proposal = await match_invoice(claude, client, fields)
            await tools.call(
                client,
                "save_proposal",
                {"invoice_id": invoice_id, "proposal": proposal.model_dump(mode="json")},
            )
        return proposal
    except Exception as error:
        _log_failure("matching", error)
        return None


async def _decide(invoice_id: int, problems: list[Reason]) -> Decision:
    """Ask the gate to pay or escalate. If there are problems already, only escalate."""
    if not problems:
        try:
            async with tools.connect(Caller.GATE) as client:
                return _decision(
                    await tools.call(client, "execute_payment", {"invoice_id": invoice_id})
                )
        except Exception as error:
            _log_failure("paying", error)
            problems = [Reason.PROCESSING_ERROR]
    # If the payment did go through and only its answer was lost, this returns that payment.
    async with tools.connect(Caller.GATE) as client:
        return _decision(
            await tools.call(
                client, "escalate_invoice", {"invoice_id": invoice_id, "reasons": problems}
            )
        )


def _decision(result: dict[str, object]) -> Decision:
    return Decision.model_validate({key: result[key] for key in ("outcome", "reasons")})


def _log_failure(step: str, error: BaseException) -> None:
    """Name the error but not its text, which can repeat what the invoice said.

    A ModelError is the exception: its text is always our own words.
    """
    while isinstance(error, BaseExceptionGroup):  # the MCP client wraps errors in groups
        error = error.exceptions[0]
    name = type(error).__name__
    if isinstance(error, ValidationError):
        name += f" ({_bad_fields(error)})"
    elif isinstance(error, ModelError):
        name += f" ({error})"
    logger.warning("%s failed, so the invoice escalates: %s", step, name)
    logger.debug("details", exc_info=error)  # off unless someone turns it on to investigate


def _bad_fields(error: ValidationError) -> str:
    """Such as "lines.2.amount: decimal_parsing". The name of an unexpected field is left out,
    because the model made it up and it could hold text from the invoice."""
    problems = []
    for problem in error.errors(include_input=False, include_context=False, include_url=False):
        place = problem["loc"][:-1] if problem["type"] == "extra_forbidden" else problem["loc"]
        problems.append(f"{'.'.join(map(str, place)) or 'reply'}: {problem['type']}")
    return ", ".join(problems)
