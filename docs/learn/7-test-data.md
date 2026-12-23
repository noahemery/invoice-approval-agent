# 7. Test data

## What it does

It makes invoices as PDFs, together with the company records behind them and the right answer for each. There are 50 practice invoices to build with and 60 held-out ones that only the final score uses. It can also make a training set of any size for the fine-tuned model.

## Follow one example

1. Start in `generator/build.py` at `price_jump()`. It calls `_change_price()`, which picks some products, places an order for them and records that they arrived.
2. Then it raises one price by 1.5% to 5%. That is the only fault, so the answer is known: escalate, with the reason `price_over_tolerance`.
3. `_finish()` adds other orders to look past, some for the same things, and puts it all in a `Case`. `_extras()` adds what real invoices print around the facts: ship-to address, sales order number, due date, item codes.
4. `draw_pdf()` in `generator/drawing.py` draws the invoice in that vendor's layout.
5. `write_set()` in `generator/files.py` saves everything in `data/practice/`. `why.json` holds one sentence per answer.

## Why it's built this way

- **The answer comes from how the invoice was built.** The other option was to run the payment rules and save what they say. Then a mistake in the rules would also be in the answers, and the test could never find it.
- **The held-out set has its own vendors, products and layouts.** Otherwise a good score could mean the agent had only learned the practice invoices.
- **Half should be paid.** An agent that always escalates scores 50%, so it can't look good.

## How it compares with real invoices

I looked at 13 sample invoices from the open-source [invoice2data](https://github.com/invoice-x/invoice2data) project, a sample of scanned business papers from [RVL-CDIP](https://huggingface.co/datasets/chainyo/rvl-cdip-invoice), and the [DocILE paper](https://arxiv.org/abs/2302.05658), which describes 6,680 labelled business documents. Nothing was copied from them. All names, products and layouts here are made up.

| On real invoices | In the first version | Now |
|---|---|---|
| Order, customer and delivery numbers sit next to the invoice number | Only the invoice and order number | 3 to 6 others, some close to the invoice number |
| Several dates | One | Invoice, due, order and ship dates |
| Long tables that run onto another page | 1 to 5 lines, one page | 1 to 17 lines, some on two pages |
| Sizes and colors of one product, often at one price | Every price was different, so the price gave the match away | Several on one order, some at the same price |
| Orders list more than one invoice bills | Order and invoice always had the same lines | Usually more on the order |
| One product on two lines, single pieces against boxes, item codes only | None | One or two invoices of each |
| Small mistakes | Totals off by up to $90, half or double the quantity | One box too many, two digits swapped |

What still isn't like real life:

- **No scans or photos.** The agent sends those to a person by design, so they would only add easy points.
- **No discounts, credits or earlier balances.** The reader hands those to a person too.
- **Half need a person.** [One industry report](https://www.tellius.com/resources/blog/blocked-invoices-three-way-match-linkage) puts the average near 18%. Half is on purpose, so that always escalating scores 50%.
- **How often each problem appears is my choice.** I found no public numbers for it.

## Check the 60 answers

```sh
uv run python -m generator review heldout
```

Open the page it names. Pick your own answer first, then compare. If an answer is wrong, the fix goes in the generator, followed by `uv run python -m generator heldout`.

## Make 10 by hand

`h-051` to `h-060` are stand-ins that wait for your own invoices. Five should be paid and five shouldn't, so keep each one's outcome the same.

1. Run `uv run python -m generator hand h-051`. It writes `data/heldout/hand/h-051.json` with the stand-in's answer.
2. Make your own invoice for the same order, in Word, Google Docs or on paper with a phone photo. Messy is good. Save it as `data/heldout/hand/h-051.pdf`.
3. Change the JSON file so it says exactly what your invoice says.
4. Run `uv run python -m generator heldout`.

## Break it

In `generator/practice_catalog.py`, change the vendor name `Harrowpine Hardware LLC` to `Voltmere Electric Wholesale`, which is a held-out vendor. Run `uv run pytest tests/test_generator.py`. `test_heldout_shares_no_vendor_layout_or_product_with_practice` should fail. So does the test that compares the saved files with the generator. Change it back.

## Interview questions

<details><summary>How do you know the test answers are right?</summary>

Each invoice starts out correct and gets one known fault, so the answer is decided before any rule runs. A separate check of the arithmetic agreed with every answer, and I checked the 60 held-out ones by hand without seeing the stored answer first. (Say the last part only once it's true.)
</details>

<details><summary>Isn't made-up data too easy?</summary>

The first version was. Simple code that paired lines by price got 49 of the 50 practice invoices right, so the set couldn't show what the AI adds. I compared it with real invoices and rebuilt it: similar products at one price, extra reference numbers and dates, longer orders and one-box mistakes. A score on it still doesn't promise the same score on real invoices. The hand-made ones test what my generator didn't think of.
</details>

<details><summary>What stops you from tuning to the held-out set?</summary>

It shares no vendor, product or layout with the practice set, and the project rules say not to open it while working on the reader, matcher or prompts. That is a rule, not a lock. If I had changed the prompts after reading held-out mistakes, I would need a new held-out set.
</details>
