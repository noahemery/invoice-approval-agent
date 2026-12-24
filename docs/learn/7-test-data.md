# 7. Test data

## What it does

It makes invoices as PDFs, together with the company records behind them and the right answer for each. There are 50 practice invoices to build with and 60 held-out ones that only the final score uses. For the fine-tuned model it can make a training set of any size, plus two development sets and a final test set.

## Follow one example

1. Start in `generator/build.py` at `price_jump()`. It calls `_change_price()`, which picks some products, places an order for them and records that they arrived.
2. Then it raises one price by 1.5% to 5%. That is the only fault, so the answer is known: escalate, with the reason `price_over_tolerance`.
3. `_finish()` adds other orders to look past, some for the same things, and puts it all in a `Case`. `_extras()` adds what real invoices print around the facts: ship-to address, sales order number, due date, item codes.
4. `draw_pdf()` in `generator/drawing.py` draws the invoice in that vendor's layout.
5. `write_set()` in `generator/files.py` saves everything in `data/practice/`. `why.json` holds one sentence per answer.

## Why it's built this way

- **The answer comes from how the invoice was built.** The other option was to run the payment rules and save what they say. Then a mistake in the rules would also be in the answers, and the test could never find it.
- **Every set that gives a score has its own vendors, products and layouts.** Otherwise a good score could mean the agent had only learned the practice invoices.
- **Half should be paid.** An agent that always escalates scores 50%, so it can't look good.

## How it compares with real invoices

The set was compared with 13 sample invoices from the open-source [invoice2data](https://github.com/invoice-x/invoice2data) project, a sample of scanned business papers from [RVL-CDIP](https://huggingface.co/datasets/chainyo/rvl-cdip-invoice), and the [DocILE paper](https://arxiv.org/abs/2302.05658), which describes 6,680 labelled business documents. Nothing was copied from them. All names, products and layouts here are made up.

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
- **How often each problem appears was chosen by hand.** No public numbers turned up for it.

## The sets for the fine-tuned model

The first training set had 4 designs and 64 vendors. The small model read 49 of 50 practice invoices with those designs fully right, but only 42 of 60 with new ones. The likely cause is that it learned the designs instead of how to read. So there are four newer sets:

| Set | Invoices | Vendors | Designs | Used for |
|---|---|---|---|---|
| `data/train`, not saved in Git | any number | 600 | 600, one per vendor | training |
| `data/dev` | 100 | 48 | 6, drawn by hand | scoring as often as you like, and learning from the misses |
| `data/dev2` | 100 | 48 | 6 others, drawn by hand | checking that a gain on `data/dev` holds on other pages |
| `data/final` | 200 | 96 | its own, drawn by hand | one score per finished model |

- **Training designs are put together at random.** `mix()` in `generator/mixed_layouts.py` picks a header, where the numbers and dates sit, the columns and their order, labels, money style and where the totals go. Drawing 600 by hand was the other option, and it would have taken far too long.
- **Misses on `data/dev` show what training lacks.** The second model misread items spread over two rows, order numbers under labels like "Against your order", ordered columns placed after the billed one, and descriptions with an inch mark. Its training pages had none of those. Now two thirds of the training designs have at least one hard feature, in many wordings and arrangements, and a third stay plain.
- **Misses on `data/dev2` don't go back into training.** A set stops being a fair check once the training pages are shaped after it, which is what happened to `data/dev`.
- **Vendors and products are made up from word lists.** `generator/made_up.py` joins them, and no two sets share a name, product or design. A test checks that.
- **Dates, bank accounts and order numbers vary too.** They follow one pattern in the practice set, which a model could learn by heart.
- **The same author wrote all of them.** Common labels such as "Invoice no." appear in more than one set, and the sums, the buyer and the kinds of mistakes work the same way. A good final score shows the model reads new designs, not that it reads every real invoice.

```sh
uv run python -m generator train --count 5000 --seed 1
```

That takes about two minutes. To make the first version of the training set again, use commit `7b7f3bc`.

## Check the 60 answers

```sh
uv run python -m generator review heldout
```

Open the page it names. Pick your own answer first, then compare. If an answer is wrong, the fix goes in the generator, followed by `uv run python -m generator heldout`.

## Make 10 by hand

`h-051` to `h-060` are stand-ins that wait for hand-made invoices. Five should be paid and five shouldn't, so keep each one's outcome the same.

1. Run `uv run python -m generator hand h-051`. It writes `data/heldout/hand/h-051.json` with the stand-in's answer.
2. Make your own invoice for the same order, in Word, Google Docs or on paper with a phone photo. Messy is good. Save it as `data/heldout/hand/h-051.pdf`.
3. Change the JSON file so it says exactly what your invoice says.
4. Run `uv run python -m generator heldout`.

## Break it

In `generator/practice_catalog.py`, change the vendor name `Harrowpine Hardware LLC` to `Voltmere Electric Wholesale`, which is a held-out vendor. Run `uv run pytest tests/test_generator.py`. `test_no_two_sets_share_a_vendor_design_or_product` should fail. So does the test that compares the saved files with the generator. Change it back.

## Check your understanding

Answer each one yourself before you open it.

<details><summary>How do you know the test answers are right?</summary>

Each invoice starts out correct and gets one known fault, so the answer is decided before any rule runs. A separate check of the arithmetic agreed with every answer. A check by hand of the 60 held-out ones is still to do.
</details>

<details><summary>Isn't made-up data too easy?</summary>

The first version was. Simple code that paired lines by price got 49 of the 50 practice invoices right, so the set couldn't show what the AI adds. It was then compared with real invoices and rebuilt: similar products at one price, extra reference numbers and dates, longer orders and one-box mistakes. A score on it still doesn't promise the same score on real invoices. Hand-made invoices would test what the generator didn't think of.
</details>

<details><summary>What stops the agent from being tuned to the held-out set?</summary>

It shares no vendor, product or layout with the practice set, and the project rules say not to open it while working on the reader, matcher or prompts. That is a rule, not a lock. If the prompts were changed after reading held-out mistakes, a new held-out set would be needed.
</details>
