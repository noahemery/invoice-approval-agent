# 4. Reader and matcher

## What it does

The reader sends the PDF to Claude and gets fixed fields back. The matcher lets Claude look up the company's records, then propose which order and lines the invoice belongs to. The pipeline joins them to the payment gate, and sends the invoice to a person when any step fails.

## Follow one example

1. Start at `process_invoice()` in `pipeline.py`. It calls five steps: read, check the page, save, match, decide.
2. `read_invoice()` in `reader.py` sends the PDF with no tools. The reply has to fit `ReaderReply`, and then `InvoiceFields`.
3. `check_page()` compares those fields with the PDF's own text, without a model. If they disagree, the invoice goes to a person and the matcher never runs.
4. `match_invoice()` in `matcher.py` is the agent loop. Claude asks for a lookup, our code runs it on the MCP server, and the result goes back. This repeats until Claude answers with a `Proposal`, up to 10 turns.
5. `_decide()` calls `execute_payment` with the gate's token. It sends only the invoice id, because the server loads the facts itself.

`test_an_invoice_goes_from_pdf_to_payment` in `tests/test_pipeline.py` runs this whole path with made-up Claude replies.

## Why it's built this way

- **The work is split between two model calls.** The one that sees the vendor's document has no tools. The one with tools never sees the document, only fields that passed checks. A single agent with the PDF and the tools would be simpler, but text hidden in a PDF could then steer the lookups directly. The fields still hold vendor text, so the gate assumes both can be fooled.
- **The matcher model can't save its own proposal.** `save_proposal` accepts any invoice id, so a fooled model could replace another invoice's proposal. The model only returns its answer, and our code saves it under the right id.
- **The loop is written by hand.** The SDK has a ready-made one. Ours is about 15 lines, and it shows exactly where we limit turns, refuse unexpected tools and stop on a cut-off reply.

## Break it

In `llm.py`, delete the last `if` in `ask()`, the one that raises `ModelError`. Then run `uv run --env-file .env pytest tests/test_reader.py`. `test_a_reply_that_stopped_early_is_never_used` should fail, because a reply that was cut off or refused can still look complete.
