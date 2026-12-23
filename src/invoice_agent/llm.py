"""One way to call Claude, shared by the reader and the matcher.

It adds up what an invoice costs, including calls whose reply is thrown away,
stops an invoice that gets too expensive, and refuses any reply that didn't
finish normally.
"""

import logging
import time
from decimal import Decimal

from anthropic import AsyncAnthropic, Omit, omit, transform_schema
from anthropic.types import Message, MessageParam, OutputConfigParam, ToolParam, Usage
from pydantic import BaseModel

from invoice_agent import settings

logger = logging.getLogger(__name__)

# US dollars per million tokens (input, output), from the Claude price list in December 2026.
PRICES = {
    "claude-opus-5-6": (Decimal("4.00"), Decimal("20.00")),
    "claude-sonnet-5-6": (Decimal("2.00"), Decimal("10.00")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}
# Haiku 5.5 charges more when one request holds over 100,000 tokens.
LONG_REQUEST = 100_000
LONG_PRICES = {"claude-haiku-5-5": (Decimal("0.50"), Decimal("2.50"))}

MAX_COST_USD = Decimal("0.25")  # per invoice; a normal one costs far less
MAX_TOKENS = 16_000


class ModelError(Exception):
    """Claude replied, but not with something we can use.

    The message is logged, so never put words from a reply or an invoice in it.
    """


class Claude:
    """The calls made for one invoice, what they have cost so far, and what ended them early."""

    def __init__(self, client: AsyncAnthropic) -> None:
        self._client = client
        self.cost_usd = Decimal(0)
        self.stopped_by: str | None = None

    async def ask(
        self,
        *,
        system: str,
        messages: list[MessageParam],
        tools: list[ToolParam] | None = None,
        reply: type[BaseModel] | None = None,
    ) -> Message:
        """Send one request. `reply` makes Claude answer in that shape."""
        if settings.MODEL not in PRICES:
            raise ValueError(f"add the price of {settings.MODEL} to PRICES before using it")
        output: OutputConfigParam = {"effort": "medium"}
        if reply is not None:
            output["format"] = {"type": "json_schema", "schema": transform_schema(reply)}
        tools_or_none: list[ToolParam] | Omit = tools if tools else omit
        started = time.monotonic()
        message = await self._client.messages.create(
            model=settings.MODEL,
            max_tokens=MAX_TOKENS,
            system=system,
            messages=messages,
            tools=tools_or_none,
            output_config=output,
        )
        cost = _cost(message.usage)
        self.cost_usd += cost
        logger.info(
            "%s: %d tokens in, %d out, $%s, %.1f s, %s",
            settings.MODEL,
            message.usage.input_tokens,
            message.usage.output_tokens,
            cost,
            time.monotonic() - started,
            message.stop_reason,
        )
        if self.cost_usd > MAX_COST_USD:
            raise ModelError(f"this invoice cost more than ${MAX_COST_USD}")
        # Cut off, refused or didn't fit the shape: the content can't be trusted to be complete.
        if message.stop_reason not in ("end_turn", "tool_use"):
            self.stopped_by = message.stop_reason
            raise ModelError(f"stopped early: {message.stop_reason}")
        return message


def _cost(used: Usage) -> Decimal:
    prices = PRICES[settings.MODEL]
    if used.input_tokens > LONG_REQUEST:
        prices = LONG_PRICES.get(settings.MODEL, prices)
    return (used.input_tokens * prices[0] + used.output_tokens * prices[1]) / 1_000_000


def last_text(message: Message) -> str:
    """The answer. Thinking and progress notes can come before it."""
    texts = [block.text for block in message.content if block.type == "text"]
    if not texts:
        raise ModelError("the reply has no text")
    return texts[-1]
