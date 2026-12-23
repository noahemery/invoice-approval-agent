# Where to start

There are ten learning pages. You need five of them before December 24. The rest can wait until you've applied.

## 1. Set up, 10 minutes

You need git and [uv](https://docs.astral.sh/uv/getting-started/installation/).

```sh
git clone https://github.com/noahemery/invoice-approval-agent
cd invoice-approval-agent
git switch claude/project-thread-p0d0kx   # the branch with the payment rules
uv run pytest tests/test_gate.py -q
```

You should see `57 passed`.

## 2. Read what the rules work with, 15 minutes

Read [1. Foundation](1-foundation.md), and open `models.py` next to it. Look closely at `GateFacts`. It holds everything the rules can see.

## 3. Learn the payment rules, about 45 minutes

Read [3. Payment gate](3-payment-gate.md) with `gate.py` open beside it. Then, for each of the five checks:

1. Say out loud what it stops and why.
2. Break it on purpose, such as deleting one condition, and guess which test will fail.
3. Run the tests to see if you were right, then undo the change.

You also choose one number: how much tax plus shipping can add before a person looks. It's `extra_charges_cap_pct` in `config/policy.toml`, and 15% is only a placeholder.

## 4. Follow an invoice from start to finish, 45 minutes

Read these in order. After each one, close it and explain it out loud.

1. [4. Reader and matcher](4-reader-and-matcher.md): how the PDF becomes a suggestion.
2. [4b. Page check](4b-page-check.md): how plain code catches a fooled reader.
3. [2. MCP server](2-mcp-server.md): who may do what, and how it's logged.

## 5. Get it into `main`

Finished pieces wait on the `overnight` branch. Once you can explain the rules:

1. Merge pull request 2, the payment rules, into `overnight`.
2. Ask for the full scoring run on the 60 held-out invoices. That gives the first real score.
3. Ask for one pull request from `overnight` to `main`, and merge it with **Create a merge commit**. It includes the foundation, so pull request 1 closes by itself.

## Leave for later

| Page | Read it before |
| --- | --- |
| [7. Test data](7-test-data.md) | you check the 60 held-out answers |
| [9. Evaluation](9-evaluation.md) | you quote a score to anyone |
| [10. Attacks](10-attacks.md) | you talk about prompt injection results |
| [12. AWS](12-aws.md) | you deploy |
| [13. Fine-tuned model](13-fine-tuned-model.md) | you train it |

## Three things to be able to say without notes

- Why a model never decides whether to pay.
- What happens when a model is fooled, including the one gap that is still open.
- How you know the rules are right.
