# Invoice approval agent

An agent that matches invoices to purchase orders and receipts, pays the clean ones under a limit, and sends everything else to a person with a reason. Payments are simulated.

**Models read and suggest. Plain code decides whether money moves.** An invoice is text written by an outsider, so the design assumes a model can be fooled and limits what that can do. Payments only go to an approved vendor's account on file, for goods on an open order that have arrived and haven't been billed, up to a set limit. Plain code also compares what the model read with the PDF itself. One gap is known: a model could still match an invoice line to the wrong line of a real order, and the rules can't tell.

## How it works

1. **Reader:** a model with no tools turns the PDF into fixed fields.
2. **Matcher:** a model with read-only tools finds the purchase order and receipt, then proposes a match.
3. **Payment gate:** ordinary Python reloads the real records, checks every rule, then pays or escalates.

All data access goes through one MCP server that checks permissions per tool and logs every call.

## Status

| Part | State |
| --- | --- |
| Database, shared data shapes, append-only audit log | Working |
| MCP server with per-tool permissions | Working |
| Payment rules | Not started. Every invoice escalates until they exist. |
| Reader and matcher | Working with made-up model replies. Not yet measured on real invoices. |
| Measured accuracy | Not measured yet |
| Prompt injection tests | Not started |
| AWS deployment | Not started |

## Run it

You need Docker.

```sh
docker compose up -d db
docker compose run --build --rm setup
docker compose up --build -d server   # MCP server at http://localhost:8000/mcp
```

To run the checks, install [uv](https://docs.astral.sh/uv/), then:

```sh
cp .env.example .env
uv run --env-file .env pytest
uv run ruff check && uv run mypy
```
