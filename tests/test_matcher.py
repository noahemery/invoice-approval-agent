"""The matcher against the real server. Only Claude's replies are made up."""

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fake_claude import FakeClaude, message, text, tool_call
from pydantic import ValidationError
from test_contracts import clean_facts
from test_server import Api, Shop

from invoice_agent import db, settings
from invoice_agent.access import TOOL_SCOPES, Caller, Scope
from invoice_agent.llm import Claude, ModelError
from invoice_agent.matcher import MAX_TURNS, match_invoice
from invoice_agent.models import InvoiceFields, Proposal

pytestmark = pytest.mark.anyio

READ_TOOLS = {tool for tool, scope in TOOL_SCOPES.items() if scope is Scope.RECORDS_READ}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def api(database: tuple[str, str]) -> AsyncIterator[Api]:
    running = Api(database[1])
    async with running.app.router.lifespan_context(running.app):
        yield running


@pytest.fixture
def shop(database: tuple[str, str]) -> Iterator[Shop]:
    with db.connect(database[0]) as conn:
        conn.autocommit = True
        yield Shop(conn)


async def match(api: Api, fake: FakeClaude, fields: InvoiceFields | None = None) -> Proposal:
    async with api.client(Caller.MATCHER) as client:
        try:
            return await match_invoice(Claude(fake.client), client, fields or clean_facts().invoice)
        except Exception as error:
            failure = error  # raised inside the block, it would arrive wrapped in a group
    raise failure


def answer(shop: Shop) -> dict[str, Any]:
    return text(shop.proposal().model_dump(mode="json"))


async def test_the_model_looks_things_up_then_proposes(api: Api, shop: Shop) -> None:
    fake = FakeClaude(
        message(
            tool_call("get_purchase_order", {"po_number": shop.po}, "a"),
            tool_call("get_purchase_order", {"po_number": "nope"}, "b"),
        ),
        message(answer(shop)),
    )
    assert await match(api, fake) == shop.proposal()

    found, missing = fake.requests[1]["messages"][-1]["content"]
    assert (found["tool_use_id"], found["is_error"]) == ("a", False)
    assert json.loads(found["content"])["po_number"] == shop.po
    assert (missing["tool_use_id"], missing["is_error"]) == ("b", True)
    assert "no purchase order" in missing["content"]


async def test_the_model_is_only_offered_lookups(api: Api, shop: Shop) -> None:
    fake = FakeClaude(message(answer(shop)))
    await match(api, fake)
    assert {tool["name"] for tool in fake.requests[0]["tools"]} == READ_TOOLS


async def test_the_model_gets_numbered_lines_but_no_bank_account(api: Api, shop: Shop) -> None:
    fields = clean_facts().invoice.model_copy(update={"bank_account": "bank-account-987"})
    fake = FakeClaude(message(answer(shop)))
    await match(api, fake, fields)
    sent = json.dumps(fake.requests[0]["messages"])
    assert "bank-account-987" not in sent
    assert 'invoice_line\\": 0' in sent


@pytest.mark.parametrize("tool", ["save_proposal", "execute_payment", "made_up"])
async def test_a_tool_it_was_not_given_is_never_called(api: Api, shop: Shop, tool: str) -> None:
    """The matcher's token could save a proposal, so the server alone wouldn't stop this one."""
    victim = shop.unread()
    arguments = {"invoice_id": victim, "proposal": shop.proposal().model_dump(mode="json")}
    with pytest.raises(ModelError, match="not given"):
        await match(api, FakeClaude(message(tool_call(tool, arguments))))
    assert shop.log(victim) == []


async def test_a_model_that_never_answers_is_stopped(api: Api) -> None:
    looping = [message(tool_call("find_vendors", {"name": "Acme"})) for _ in range(MAX_TURNS + 5)]
    fake = FakeClaude(*looping)
    with pytest.raises(ModelError, match="no proposal"):
        await match(api, fake)
    assert len(fake.requests) == MAX_TURNS


async def test_an_invoice_that_gets_too_expensive_is_stopped(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """At $4 per million tokens, the second reply takes the total past $0.25."""
    monkeypatch.setattr(settings, "MODEL", "claude-opus-5-6")
    look_up = tool_call("find_vendors", {"name": "Acme"})
    fake = FakeClaude(*[message(look_up, tokens_in=40_000) for _ in range(5)])
    with pytest.raises(ModelError, match="cost more than"):
        await match(api, fake)
    assert len(fake.requests) == 2


async def test_a_lookup_in_a_reply_that_stopped_early_is_not_run(api: Api, shop: Shop) -> None:
    cut_off = message(tool_call("find_vendors", {"name": shop.tag}), stop_reason="max_tokens")
    with pytest.raises(ModelError, match="max_tokens"):
        await match(api, FakeClaude(cut_off))
    row = shop.conn.execute(
        "SELECT count(*) AS calls FROM audit_log WHERE arguments->>'name' = %s", [shop.tag]
    ).fetchone()
    assert row == {"calls": 0}


async def test_a_proposal_with_missing_parts_fails(api: Api) -> None:
    with pytest.raises(ValidationError):
        await match(api, FakeClaude(message(text({"vendor_id": 1}))))
