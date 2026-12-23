"""How the pipeline calls the MCP server: one connection and one token per caller."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp_types import CallToolResult, TextContent

from invoice_agent import settings
from invoice_agent.access import Caller

CALL_SECONDS = 30


class ToolFailed(Exception):
    """The server ran the tool and reported an error."""


@asynccontextmanager
async def connect(caller: Caller) -> AsyncIterator[Client]:
    headers = {"Authorization": f"Bearer {settings.caller_token(caller)}"}
    async with httpx2.AsyncClient(headers=headers, timeout=CALL_SECONDS) as http:
        transport = streamable_http_client(settings.server_url(), http_client=http)
        async with Client(transport, read_timeout_seconds=CALL_SECONDS) as client:
            yield client


async def call(client: Client, tool: str, arguments: dict[str, Any]) -> Any:
    """For our own code: return the result, or raise if the tool reported an error."""
    result = await client.call_tool(tool, arguments)
    if result.is_error:
        raise ToolFailed(f"{tool} failed: {error_text(result)}")
    return result.structured_content


def error_text(result: CallToolResult) -> str:
    return " ".join(part.text for part in result.content if isinstance(part, TextContent))
