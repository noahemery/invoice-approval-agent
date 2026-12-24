# 12. AWS

## What it does

It puts the agent behind a public web page where anyone can upload an invoice and see the decision. The page runs on AWS Lambda, which starts a container when someone visits and charges nothing for compute while idle. A daily limit stops strangers from running up the Claude bill.

## Follow one example

1. Start in `src/invoice_agent/web.py` at `upload()`. A visitor's PDF arrives here.
2. `read_pdf()` checks the type and stops reading at 4 MB.
3. `claim_upload()` counts it against today's limit. If the database can't count it, nothing else runs.
4. `process_invoice()` does the real work: read, match, decide. The page knows nothing deeper than that.
5. `describe()` turns the result into plain words, `check_results()` works out which rules passed, and `page/page.js` shows both.

The page shows each sample as a picture, stored in `page/previews/`. After changing the practice set or the list of samples, draw them again with `uv run python -m generator.previews`. A test fails if you forget.

On AWS, `deploy/start.py` runs both the tool server and the page in one container. Only the page can be reached from outside. A small adapter turns Lambda's events into ordinary web requests, so the same page runs on a laptop. Start each of these in its own terminal:

```sh
uv run --env-file .env invoice-agent serve
DAILY_UPLOAD_LIMIT=10 uv run --env-file .env uvicorn invoice_agent.web:app --port 8080
```

Then open http://localhost:8080.

## Why it's built this way

- **Lambda instead of an always-on server.** A demo is idle most of the time. The cost is a slow first visit after a quiet spell, while the container starts.
- **The limit is counted in the database, in one statement.** Lambda can run many copies at once, so a counter in memory would give each copy its own limit. Reading the count and then writing it would let two visitors both take the last upload.
- **GitHub holds no AWS key.** For each deploy it proves which repository and branch it is, and AWS gives it access for about an hour. A stored key would work until someone noticed it had leaked.
- **Permissions live in a separate template.** The deploy role can update one function but can't create or change roles, so a bad deploy can't give itself more power.

- **The samples can be paid again and again.** Once a sample is paid, the next visitor would get "already paid". So the demo undoes visitors' payments after 15 minutes. The page's account can't delete payments, so the owner gives it one function that does only this. Real databases never get that function, and the audit log keeps everything.

## Break it

In `claim_upload()`, delete `WHERE today.used < %s` and the `[limit],` value below it. Run the tests. `test_uploads_stop_at_the_daily_limit` and `test_visitors_at_the_same_moment_cannot_pass_the_limit` should fail.

## Check your understanding

Answer each one yourself before you open it.

<details><summary>What stops someone from running up the API bill?</summary>

Uploads are off until the owner sets a number. After that there are three layers: a daily limit across all visitors, checked before any model runs; a monthly spending limit on the API key; and an email alert for the AWS side. If the count can't be recorded, the upload is refused. The weak spot is that one visitor can use up the whole day's limit, which costs the demo its availability but not money.
</details>

<details><summary>An invoice is untrusted. How could it attack the web page?</summary>

Its text could contain HTML that runs in the visitor's browser. The page adds every value as text and never as HTML, and a browser rule blocks scripts that don't come from the site itself. The uploaded file's name is never read.
</details>

<details><summary>Where are the secrets?</summary>

In AWS Parameter Store, encrypted. The container loads them when it starts, so they aren't in GitHub, the image or the function's settings. The database owner's login is never there, and the page refuses to start if it finds it.
</details>
