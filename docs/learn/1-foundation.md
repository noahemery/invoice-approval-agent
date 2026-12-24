# 1. Foundation

## What it does

It sets up the database, the data shapes every part shares, and the list of who may use which tool. It also adds the automatic checks that run on every pull request.

## Follow one example

1. Start in `models.py` and read `InvoiceFields`. That is what the reader will return.
2. Read `GateFacts`. It puts the invoice next to the real order, receipt and vendor.
3. Open `gate.py`. `decide()` takes those facts and returns a `Decision`: pay, or escalate with reasons.
4. In `schema.sql`, find `payments`. The `one_payment_per_invoice` index below it is what stops a retry from paying twice. It compares numbers through `invoice_key`, so `INV-1` and `inv-1 ` count as the same invoice.

## Why it's built this way

- **The database enforces the important promises.** Code can have bugs, so the database itself refuses a second payment or an edit to the audit log. The other option was to check in Python only, which any new code path could skip.
- **The audit log has two locks.** The app's account has no permission to edit it, and a trigger refuses edits even from the owner. An owner could still remove the trigger, so a real company would also copy the log somewhere the owner can't reach.
- **Money is `Decimal`.** In Python, `0.1 + 0.2 == 0.3` is false for ordinary floats.

## Break it

In `schema.sql`, find the `one_payment_per_invoice` index and change `invoice_key(invoice_number)` to `invoice_number`. Start a fresh database with `docker compose down -v && docker compose up -d db`, then run the tests. `test_the_same_invoice_cannot_be_paid_twice` should fail for every spelling except the exact copy. Change it back and reset the database again.
