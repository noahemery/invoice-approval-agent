"""A stand-in for the Claude API. The real SDK runs, but no request leaves the machine."""

import json
from typing import Any

import httpx2
from anthropic import AsyncAnthropic, DefaultAsyncHttpxClient

from invoice_agent import settings


def text(body: object) -> dict[str, Any]:
    return {"type": "text", "text": body if isinstance(body, str) else json.dumps(body)}


def tool_call(name: str, arguments: dict[str, Any], call_id: str = "toolu_1") -> dict[str, Any]:
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments}


def message(
    *content: dict[str, Any], stop_reason: str | None = None, tokens_in: int = 1000
) -> httpx2.Response:
    """A reply that used 1,000 tokens in, unless told otherwise, and 100 out."""
    calls_tool = any(block["type"] == "tool_use" for block in content)
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": settings.MODEL,
            "content": list(content),
            "stop_reason": stop_reason or ("tool_use" if calls_tool else "end_turn"),
            "stop_sequence": None,
            "usage": {"input_tokens": tokens_in, "output_tokens": 100},
        },
    )


class FakeClaude:
    """Gives the replies in order and keeps the requests it was sent."""

    def __init__(self, *replies: httpx2.Response | Exception) -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []
        self.client = self.stand_in_for(AsyncAnthropic(api_key="unused", max_retries=0))

    def stand_in_for(self, client: AsyncAnthropic) -> AsyncAnthropic:
        """The same client and settings, but its requests come here."""
        return client.with_options(
            api_key="not-a-real-key",
            base_url="http://claude.test",
            http_client=DefaultAsyncHttpxClient(transport=httpx2.MockTransport(self._answer)),
        )

    def _answer(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
