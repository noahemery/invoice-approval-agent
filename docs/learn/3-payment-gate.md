# 3. Payment gate

## What it does

`decide()` in `gate.py` takes the facts about one invoice and returns pay or escalate. It lists every reason to escalate, and it pays only when that list is empty. No AI runs here, so the same facts always give the same answer.

## Follow one example

Start in `tests/test_gate.py` with `facts()`. It is a clean invoice: ten bolts at 2.50 from Acme, for 25.00.

1. `vendor` is Acme's record. Acme is approved, and its bank account matches the one printed on the invoice.
2. `purchase_order` is open, belongs to Acme and has one line: ten bolts at 2.50. Its number is the one printed on the invoice.
3. `proposal` is the matcher's suggestion that invoice line 0 is order line 1. Invoice lines count from 0 and order lines from 1.
4. `received` says ten bolts arrived, and `billed` is empty, so all ten can be billed.
5. The numbers add up, there is no tax or shipping, the currency is USD, the total is under the limit, and nothing is a duplicate. `test_clean_invoice_is_paid` expects pay.

Now open `gate.py` and follow the same invoice through `decide()`. It calls five checks, and each returns a list of reasons. All of them come back empty, so the invoice is paid. Every other test changes one of the facts and names the reason it expects.

## The rules

| Where | The rule in words | Tests |
| --- | --- | --- |
| `check_vendor()` | The vendor exists and is approved. The bank account on the invoice is the one on file, and a missing one doesn't count as a match. | `test_vendor` |
| `check_order()` | The order exists, is open and belongs to this vendor. If the invoice prints an order number, it is this order's, ignoring capitals and surrounding spaces. | `test_order` |
| `check_lines()` | Each invoice line matches exactly one line that exists on the order. No match points to an invoice line that doesn't exist. | `test_match` |
| `check_lines()` | Each unit price is within 1% of the order, above or below. Exactly 1% pays. | `test_price` |
| `check_lines()` | For each order line, this invoice plus what was already billed is no more than was received, and no more than was ordered. These are two separate reasons. | `test_quantity` |
| `check_totals()` | Quantity times price gives each line amount, rounded to the cent with half a cent going up. Lines add up to the subtotal. Subtotal, tax and shipping add up to the total. | `test_totals` |
| `check_policy()` | The invoice's currency is the one in the policy. A missing currency doesn't count as a match. | `test_currency` |
| `check_policy()` | Tax plus shipping is no more than the policy's share of the subtotal. Exactly at the cap pays. | `test_extra_charges` |
| `check_policy()` | The total plus recent payments on the same order is no more than the limit. Exactly at the limit pays. | `test_limit` |
| `decide()` | This invoice hasn't been paid before. | `test_duplicate` |
| `decide()` | The matcher raised no concern. | `test_concern` |
| `decide()` | Every reason that applies comes back, once each. | `test_every` |

Run one group of tests with `uv run pytest tests/test_gate.py -q -k test_vendor`. They don't need the database.

These details are easy to get wrong:

- **A missing record can't be checked.** With no vendor, the only vendor reason is "unknown". With no order, the only order reason is "not found". The other rules still run.
- **Two invoice lines can match the same order line.** `check_lines()` adds them up first, then compares the total with what arrived and what was ordered.
- **Prices and subtotals can be 0.** Dividing by one would crash, so the percentage is turned into an amount of money and compared with that.
- **`quantize` rounds half to even by default,** so 0.125 would become 0.12. Invoices print 0.13, which is why the code says `ROUND_HALF_UP`.
- **The limits come from `policy`.** They are set in `config/policy.toml`. The tests use a made-up 10% cap on extra charges, so changing the real one doesn't break them.

## Why it's built this way

- **Plain code decides, not a model.** An invoice can contain text written to fool an AI. Text can't talk an `if` statement into paying. The option it beat was asking the model whether to pay, which is less code but can be argued with.
- **It returns every reason.** Stopping at the first one is simpler, but then a person fixes one problem and the invoice comes straight back with another.
- **It only looks at facts it was given.** The database work happens elsewhere, so every rule can be tested in milliseconds.

## Break it

In `check_policy()`, change `> policy.payment_limit` to `>= policy.payment_limit`, so an invoice exactly at the limit escalates. `test_limit_exactly_reached_is_paid` and `test_limit_counts_recent_payments_on_the_same_order` should fail. Change it back.

## What it doesn't catch

- **A wrong line match at the same price.** If a fooled matcher pairs an invoice line with a different order line at the same price, no rule objects. Practice invoice `p-040` bills 33-gallon trash bags against an order for 55-gallon ones. A careful matcher leaves that line unmatched, and the invoice escalates.
- **One big purchase split across several orders.** The limit adds up recent payments on the same order only. Catching this would need a limit per vendor as well.
- **An odd invoice date.** No rule checks it.

The damage is limited. Money can only go to an approved vendor's account on file, for quantities that were ordered and arrived, up to the payment limit.

## Check your understanding

Answer each one yourself before you open it.

<details><summary>What happens if the matcher is tricked by text in the invoice?</summary>

It can't approve anything, and most tricks fail. The gate checks price, quantity, vendor and bank account against the company's own records, and the total against the limit. `test_concern_free_matcher_cannot_talk_the_gate_into_paying` shows one attempt.

One mistake can still get paid: a wrong line match at the same price. See "What it doesn't catch" above.
</details>

<details><summary>How do you know the tests would catch a wrong rule?</summary>

Most tests break one rule and expect exactly that reason, so a missing or extra reason fails. Tests at the edges, such as exactly at the limit and one cent over, catch a "more than" written as "at least". You can also break a rule on purpose and see which test fails, as in the exercise above.
</details>
