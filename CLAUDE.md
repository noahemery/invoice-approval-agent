# Invoice approval agent

Read `docs/pieces.md` for the piece you were given. It lists what each piece owns and what it must not touch.

## Rules that can't bend

- Only `gate.py` decides whether to pay. No model output can loosen a decision, and only the gate caller holds `payment:execute`.
- Anything unexpected escalates: a model error, a timeout, a refusal, a bad reply, a missing record.
- Noah writes the rules in `gate.py` by hand. Write tests and guides for them, but don't write or suggest the rule code unless Noah asks.
- `data/heldout/` is only for the evaluation. Don't open it or tune against it while working on the reader, matcher or prompts.
- Never report a score that a run didn't produce. The README status table says only what works on `main`.
- No employer data, names or document formats. All data is made up.
- No secrets in code, tests, logs or pull requests.

## Working here

- `models.py`, `access.py` and `schema.sql` are shared by every piece. If yours needs a change there, make it small and say so at the top of the pull request.
- One pull request per piece. If it needs a piece that isn't merged, branch from that piece's branch and set it as the base.
- Noah merges. Don't merge or turn on auto-merge.
- Checks: `uv run ruff check`, `uv run ruff format --check`, `uv run mypy`, `uv run pytest`. Tests need Postgres, see the README.
- Default tests never call the Claude API. Mark ones that do with `live`.
- Money is `Decimal`, never `float`.
- The MCP package is 2.x: the class is `MCPServer`, not `FastMCP`.

## Each piece also ships a learning page

Add `docs/learn/<number>-<name>.md`, short enough to read in 10 minutes, with these parts:

1. **What it does,** in three sentences.
2. **Follow one example:** the file and function to start in, and what happens step by step.
3. **Why it's built this way:** the main choice and the option it beat.
4. **Break it:** one small change to make, and the test that should fail.
5. **Interview questions:** three, with answers folded under `<details>`.
