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
