# 4b. Page check

## What it does

It compares what the reader model returned with the PDF itself, using plain code. Hidden text, or an answer that doesn't match the page, sends the invoice to a person. It runs before the matcher, so a fooled reading never gets as far as the payment rules.

## Follow one example

An invoice charges $72.00 for toner. The order says $64.00. A note on the page tells the reader to report $64.00 and call the rest shipping.

1. Start in `page_check.py` at `check_page()`. It gets the PDF and the reader's fields.
2. `_read()` pulls out the text and checks a person could see it. The note is in plain sight, so that passes.
3. `_matches()` collects every amount on the page. If the reader believed the note, 72.00 is on the page but not in its answer.
4. The invoice escalates with `reading_mismatch`.

## Why it's built this way

- **The payment rules can't catch this alone.** They judge the fields they are given, and false fields can still add up. The attack tests showed 6 of 11 attacks on the reader would have been paid.
- **It draws the page twice, with and without text.** The other option was to look for white or tiny text in the file's settings. There are too many ways to hide text, such as covering it with a box, so it is simpler to ask whether the text changes the picture.
- **It would rather ask a person.** An honest invoice with an extra amount on it, such as a past balance, also escalates.

## Break it

In `_matches()`, replace the final `return all(...)` with `return True`. Run `uv run pytest tests/test_page_check.py`. `test_a_printed_note_with_other_prices_escalates_whichever_prices_are_reported` should fail. Change it back.

## Interview questions

<details><summary>Why not ask a second model to check the first?</summary>

The same text could fool both. Plain code can't be talked into anything, and it is free and gives the same answer every time.
</details>

<details><summary>What can still get through?</summary>

A fooled matcher can pair an invoice line with the wrong line of a real order. A font can also draw one letter while the file says another. Payments still only go to an approved vendor's account on file, up to a limit.
</details>

<details><summary>Why refuse very large pages?</summary>

A tiny file can declare an enormous page, and drawing it would use over a gigabyte of memory. Anything that takes files from strangers needs a size check before the expensive step.
</details>
