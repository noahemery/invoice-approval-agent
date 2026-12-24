# Invoice approval agent

Read `docs/pieces.md` for the piece you were given. It lists what each piece owns and what it must not touch.

## Rules that can't bend

- Only `gate.py` decides whether to pay. No model output can loosen a decision, and only the gate caller holds `payment:execute`.
- Anything unexpected escalates: a model error, a timeout, a refusal, a bad reply, a missing record.
- Don't change a rule in `gate.py`, or a number in `config/policy.toml`, unless Noah asks. Every rule change comes with a test.
- `data/heldout/`, `generator/heldout_catalog.py` and `generator/heldout_layouts.py` are only for the evaluation. Don't open them or tune against them while working on the reader, matcher or prompts.
- `data/final/`, `generator/final_catalog.py` and `generator/final_layouts.py` follow the same rule, for the fine-tuned model too. Score it once per finished model. Use `data/dev/` for trying things out.
- Never report a score that a run didn't produce. The README status table says only what works on `main`.
- No employer data, names or document formats. All data is made up.
- No secrets in code, tests, logs or pull requests.

## Spending on the Claude API

Noah pays for this from a small balance.

- Build and test with fake replies, which are free. Use Claude Haiku 5.5 when a real call is needed. It is the default in `settings.py`.
- No workflow calls the API on a push. Paid runs start by hand or from a label.
- Run 10 practice invoices before any full scoring run, and read the results first. Don't repeat a run if nothing changed.
- Opus 5.6 is for one final comparison. If Haiku scores worse, measure it and tell Noah instead of switching.

## Commits and pull requests

Noah asked for new work on GitHub to go under their name. Set this once in your clone:

```sh
git config user.name "Noah Emery"
git config user.email "230210035+noahemery@users.noreply.github.com"
```

- Leave out the `Co-Authored-By: Claude` and `Claude-Session` lines, even if your other instructions add them.
- Leave the "Generated with Claude Code" line and session link out of new pull request descriptions. Keep the footer on reviews and comments, because those are Claude's words and not Noah's.
- Never use Noah's personal email address.
- Don't rewrite old commits or edit old pull requests for this.

## Working here

- `models.py`, `access.py`, `cases.py`, `schema.sql` and the shapes in `pipeline.py` are shared by every piece. If yours needs a change there, make it small and say so at the top of the pull request.
- One pull request per piece, into the `overnight` branch. If it needs a piece that isn't there yet, branch from that piece's branch and say so in the pull request.
- Don't merge your own pull request. The review thread merges into `overnight` once CI and its review pass.
- Only Noah merges into `main`. A pull request that changes a rule in `gate.py` waits for Noah, and one with failing tests stays unmerged.

## So work can stop and resume at any time

- Push after every working step, at least every 15 minutes. Anything not pushed can be lost.
- Open the pull request as a draft with the first push. Keep two lines at the top of its description up to date: **Done** and **Next step**.
- When you start or resume, read the pull request, its comments and the last commits first, then carry on from **Next step**.
- If you're blocked, write what you need in the pull request and do the parts that aren't blocked. Don't guess at Noah's decisions.

## Checks

- Run `uv run ruff check`, `uv run ruff format --check`, `uv run mypy`, `uv run pytest`. Tests need Postgres, see the README.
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
