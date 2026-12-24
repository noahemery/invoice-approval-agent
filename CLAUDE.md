# Invoice approval agent

`docs/pieces.md` lists each part of the system, the files it owns and what it must not touch.

## Rules that can't bend

- Only `gate.py` decides whether to pay. No model output can loosen a decision, and only the gate caller holds `payment:execute`.
- Anything unexpected escalates: a model error, a timeout, a refusal, a bad reply, a missing record.
- Don't change a rule in `gate.py`, or a number in `config/policy.toml`, unless the owner asks. Every rule change comes with a test.
- `data/heldout/`, `generator/heldout_catalog.py` and `generator/heldout_layouts.py` are only for the evaluation. Don't open them or tune against them while working on the reader, matcher or prompts.
- `data/final/`, `generator/final_catalog.py` and `generator/final_layouts.py` follow the same rule, for the fine-tuned model too. Score it once per finished model. Use `data/dev/` for trying things out, and `data/dev2/` to check that a gain holds on other pages. Never train on either.
- Never report a score that a run didn't produce. The README status table says only what works on `main`.
- All data is made up. No real company's data, names or document formats.
- No secrets in code, tests, logs or pull requests.

## Calls to the Claude API

- Build and test with fake replies, which are free. The default model for real calls is in `settings.py`.
- No workflow calls the API on a push. Paid runs start by hand or from a label.
- Run 10 practice invoices before a full scoring run, and read the results first.

## Working here

- `models.py`, `access.py`, `cases.py`, `schema.sql` and the shapes in `pipeline.py` are shared by every part. Keep changes to them small, and say so at the top of the pull request.
- One pull request per change, into `overnight`, the integration branch. The owner merges `overnight` into `main`.
- A pull request with failing tests stays unmerged.

## Checks

- Run `uv run ruff check`, `uv run ruff format --check`, `uv run mypy`, `uv run pytest`. Tests need Postgres, see the README.
- Default tests never call the Claude API. Mark ones that do with `live`.
- Money is `Decimal`, never `float`.
- The MCP package is 2.x: the class is `MCPServer`, not `FastMCP`.

## Each part has a page in `docs/learn/`

Name it `<number>-<name>.md` and keep it short enough to read in 10 minutes:

1. **What it does,** in three sentences.
2. **Follow one example:** the file and function to start in, and what happens step by step.
3. **Why it's built this way:** the main choice and the option it beat.
4. **Break it:** one small change to make, and the test that should fail.
5. **What it doesn't catch,** where there is a known gap.
6. **Check your understanding:** two or three questions, with answers folded under `<details>`.

Write for anyone learning from the project. `docs/learn/README.md` is the walkthrough that links the pages in order.
