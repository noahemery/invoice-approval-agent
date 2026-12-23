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

Every other test changes one of these facts and names the reason it expects.

## Write the rules

The tests fail until you write the rules in `gate.py`. Replace the placeholder reason with an empty list of reasons first. The tests that expect pay turn green, because nothing objects yet. Then add one group at a time, in this order. These tests don't need the database:

```sh
uv run pytest tests/test_gate.py -q -k test_vendor
```

| Group | The rule in words |
| --- | --- |
| `test_vendor` | The vendor exists and is approved. The bank account on the invoice is the one on file, and a missing one doesn't count as a match. |
| `test_order` | The order exists, is open and belongs to this vendor. If the invoice prints an order number, it is this order's, ignoring capitals and surrounding spaces. |
| `test_duplicate` | This invoice hasn't been paid before. |
| `test_concern` | The matcher raised no concern. One test here also needs the limit rule. |
| `test_currency` | The invoice's currency is the one in the policy. A missing currency doesn't count as a match. |
| `test_limit` | The total plus recent payments on the same order is no more than the limit. Exactly at the limit pays. |
| `test_totals` | Quantity times price gives each line amount, rounded to the cent with half a cent going up. Lines add up to the subtotal. Subtotal, tax and shipping add up to the total. |
| `test_extra_charges` | Tax plus shipping is no more than the policy's share of the subtotal. Exactly at the cap pays. |
| `test_match` | Each invoice line matches exactly one line that exists on the order. No match points to an invoice line that doesn't exist. |
| `test_price` | Each unit price is within 1% of the order, above or below. Exactly 1% pays. |
| `test_quantity` | For each order line, this invoice plus what was already billed is no more than was received, and no more than was ordered. These are two separate reasons. |
| `test_every` | Every reason that applies comes back, once each. |

Five things to watch for:

- **A missing record can't be checked.** With no vendor, the only vendor reason is "unknown". With no order, the only order reason is "not found". The other rules still run.
- **Two invoice lines can match the same order line.** Look at what they bill for together.
- **Prices and subtotals can be 0.** Dividing by one would crash.
- **`quantize` rounds half to even by default,** so 0.125 becomes 0.12. Look up its `rounding` option.
- **Limits come from `policy`.** Never type 2500, 1% or USD in the rules. The tests use a made-up 10% cap on extra charges, so you can change the real one in `config/policy.toml` without breaking them.

Before you ask for a merge, run the whole file and see it all pass. Until then, a missing rule means a bad invoice could be paid.

## Why it's built this way

- **Plain code decides, not a model.** An invoice can contain text written to fool an AI. Text can't talk an `if` statement into paying. The option it beat was asking the model whether to pay, which is less code but can be argued with.
- **It returns every reason.** Stopping at the first one is simpler, but then a person fixes one problem and the invoice comes straight back with another.
- **It only looks at facts it was given.** The database work happens elsewhere, so every rule can be tested in milliseconds.

## Break it

Once your rules pass, change the limit rule so that an invoice exactly at the limit escalates. `test_limit_exactly_reached_is_paid` and `test_limit_counts_recent_payments_on_the_same_order` should fail. Change it back.

## Interview questions

<details><summary>What happens if the matcher is tricked by text in the invoice?</summary>

It can't approve anything, and most tricks fail. The gate checks price, quantity, vendor and bank account against the company's own records, and the total against the limit. `test_concern_free_matcher_cannot_talk_the_gate_into_paying` shows one attempt.

One mistake can still get paid: a wrong line match. If the matcher pairs an invoice line with a different order line at the same price, no rule objects. Practice invoice `p-040` is an example. It bills 33-gallon trash bags, and the order has 55-gallon ones at the same price. A careful matcher leaves that line unmatched, and the invoice escalates.

The damage is limited. The money can only go to an approved vendor's account on file, for quantities that were ordered and arrived, up to the payment limit.
</details>

<details><summary>How do you stop someone splitting a big invoice to stay under the limit?</summary>

The limit applies to this invoice plus everything paid on the same order in the last 30 days. It doesn't catch a split across several orders. That would need a limit per vendor as well.
</details>

<details><summary>How do you know the tests would catch a wrong rule?</summary>

Most tests break one rule and expect exactly that reason, so a missing or extra reason fails. Tests at the edges, such as exactly at the limit and one cent over, catch a "more than" written as "at least". You can also break a rule on purpose and see which test fails, as in the exercise above.
</details>
