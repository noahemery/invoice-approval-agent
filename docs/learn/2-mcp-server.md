# 2. MCP server

## What it does

It is the only door to the company's records. Every program that wants to look something up, save something or pay goes through one of its nine tools. For each call it checks who is asking, whether they may use that tool, and writes the call to the audit log.

## Follow one example

The matcher has been fooled by an invoice and tries to call `execute_payment`. Start in `server.py`.

1. `CallerTokens.verify_token` turns the token into a caller, here `matcher`. A wrong token stops with a 401. Those requests aren't in the audit log, because there is no caller to name and strangers could fill it up.
2. `Guard.on_call_tool` runs before any tool. It asks `may_call` in `access.py` whether the matcher may use `execute_payment`.
3. The answer is no. `_log_and_commit` saves the refused attempt, then the matcher gets an error. The payment code never runs.

Now the same call from the `gate` caller:

1. The check passes, so `execute_payment` in `records.py` runs. It takes a lock, so only one payment is decided at a time.
2. `load_facts` reads the vendor, order, receipts and earlier payments from the database.
3. `gate.decide` looks at those facts. The invoice is paid if it says pay, and escalated otherwise.
4. Back in `Guard`, the result and its audit entry are saved in one step.

## Why it's built this way

- **The payment and its log entry are saved together.** Postgres calls this a transaction: either both are kept or neither is. The other option was to pay first and log afterwards, but a crash between the two would leave money moved with no record.
- **The permission check wraps every tool.** Putting a check inside each tool also works, until someone adds a tool and forgets it. Here a new tool is refused for everyone until it is listed in `access.py`.
- **`execute_payment` takes only an invoice id.** The caller can't send an amount or claim that the rules passed, because the server looks everything up itself.
- **Any surprise escalates.** A missing proposal, a bug in a rule or a bad line number sends the invoice to a person.

## Break it

In `server.py`, find `if not may_call(CALLER_SCOPES[caller], params.name):` and change it to `if False:`. Run `uv run --env-file .env pytest tests/test_server.py`. `test_the_matcher_cannot_pay_and_the_attempt_is_logged` should fail, along with others, because the matcher can now pay. Change it back.

## Check your understanding

Answer each one yourself before you open it.

<details><summary>What happens if the audit log can't be written?</summary>

The call fails and its work is undone, because both are in one transaction. A test makes the log reject an entry in the middle of a payment, then checks that no payment exists.
</details>

<details><summary>Two invoices for the same delivery arrive at the same moment. Can both be paid?</summary>

No. Each payment takes a database lock before reading the facts and holds it until it is saved. The second one waits, then sees the delivery as already billed. The cost is that payments happen one at a time, which is fine at this size.
</details>

<details><summary>The matcher can be fooled. What is the worst it can do with its token?</summary>

It can read vendors, orders, receipts and past invoices, and save one bad proposal per invoice. It can't replace a proposal, so it can't take back a concern it raised. It can't pay or escalate. The gate checks real records before paying, so a bad proposal alone isn't meant to be enough. `find_vendors` also leaves out bank accounts, so the matcher never sees them.
</details>
