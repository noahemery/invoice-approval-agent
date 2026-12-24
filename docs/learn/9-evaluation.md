# 9. Evaluation

## What it does

It runs the agent on invoices whose right answers are already known, then counts how often the agent was right. Wrong payments and needless escalations are counted separately, because one loses money and the other only costs a person some time. It also says how sure the score is, what each invoice cost, and how the same invoices would have gone with no AI matcher.

A run gives no score if too many invoices failed or it hit its cost limit. The report then says "no score" instead of showing a number.

## Follow one example

An invoice is over the limit, so the right answer is to escalate, but the agent pays it.

1. Start in `evals/run.py` at `_run_one()`. It empties the test database, loads that case's records, runs the agent, then looks for new rows in the payments table. It finds one and keeps its details.
2. In `evals/score.py`, `judge()` compares that with the right answer and returns `PAID_BAD_INVOICE`. Every invoice gets exactly one of four verdicts.
3. `score()` adds up the verdicts. It refuses to continue if any case has no result.
4. `rules_only()` in `evals/baseline.py` takes the same reading of the invoice and keeps the page check's answer if that stopped it. Otherwise it matches it with plain code, by company name and unit price, and asks the same payment gate.
5. `score_steps()` in `evals/reading.py` scores the two model steps on their own: which fields were read wrong, and which lines were matched to the wrong order line. If the matcher fails, all lines of that invoice count as left out. Lines left out and lines matched wrongly are counted apart, because only a wrong match could lead to a bad payment. These numbers mean something even before the payment rules exist.
6. `to_markdown()` in `evals/report.py` writes the page you see on GitHub. `evals/__main__.py` then fails the run, because one wrong payment is enough to fail.

## Why it's built this way

- **The payments table decides, not the agent's answer.** The agent could say "escalate" after money already moved. Checking only what it said would miss that.
- **A good invoice must lead to exactly one right payment.** The vendor, order, number and amount in the payments table all have to match. Comparing only "pay" with "pay" would call a $2,500 payment on a $25 invoice correct.
- **An outage is not a score.** If more than 10% of invoices fail to process, the report shows no number, because failures escalate and look like caution. A timeout or a cut-off reply is a failure. If the model declines an invoice, that is its answer, so it is scored as an escalation and counted on its own.
- **The held-out set runs once, but can be scored again.** Its raw answers are saved on the run for 90 days and never shown in the log. If a right answer turns out to be wrong, `python -m evals data/heldout --answers <folder>` scores the same saved answers again without calling the model, and the report says so.
- **A range comes with every rate.** With 60 invoices, 57 right is 95%, but the true rate is probably between 86% and 98%. The Wilson range was picked over plus-or-minus because plus-or-minus gives "100%, plus or minus 0" for a perfect run, which is far too sure.
- **Runs start by choice.** Each run calls the real model and costs money, so a push never starts one. Someone starts it by hand or adds a label to a pull request: `run-eval` for 10 practice invoices or `run-eval-practice` for all of them, on the cheapest model. `run-eval-heldout` runs the held-out set, whose report shows only totals and the ids of wrong payments, so nobody can tune against it. Each run also stops at about $1 unless told otherwise, and then gives no score, because the invoices it got through may not be typical.

## Break it

In `judge()` in `evals/score.py`, change `if not attempt.paid:` to `if attempt.decision.outcome is Outcome.ESCALATE:`. Now the score trusts what the agent said. Run the tests, and `test_the_ledger_beats_the_decision` should fail. Change it back.
