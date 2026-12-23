# Build pieces

| # | Piece | Owns | Needs |
| --- | --- | --- | --- |
| 1 | Foundation | Tables, shared shapes, permissions list, CI | |
| 2 | MCP server | `server.py`, `tests/test_server.py` | 1 |
| 3 | Payment gate | `gate.py`, `tests/test_gate.py`. Tests are written for Noah, who writes the rules. | 1 |
| 4 | Reader and matcher | `reader.py`, `matcher.py`, `pipeline.py` | 1, 2 |
| 4b | Page check | `page_check.py`, `tests/test_page_check.py` | 1 |
| 5 | Practice run | Ten practice invoices from start to finish, results written down | 3, 4, 7 |
| 6 | README | Diagram, how to run it, status | 5 |
| 7 | Test data | `generator/`, `data/practice/`, `data/heldout/` | 1 |
| 8 | Harder matching and review queue | Prompts, near-duplicate and split-invoice cases, `review.py` | 5 |
| 9 | Evaluation in CI | `evals/`, `.github/workflows/eval.yml` | 4, 7 |
| 10 | Attack documents | `data/attacks/`, attack scoring in `evals/` | 9 |
| 11 | Demo video | README update | 10 |
| 12 | AWS deployment | `deploy/`, a small review page | 5 |
| 13 | Fine-tuned small model | `finetune/` | 7, 9 |

## Notes by piece

**2. MCP server.** `save_invoice` is how an invoice enters the system. Plain pipeline code calls it once with the `intake` token, after the reader returns. It stores the fields, or null if reading failed, and returns the invoice id. The app can't change them afterwards, and the call is logged like any other. The reader model holds no token.

Implement every tool in `access.TOOL_SCOPES`. Give each caller its own token, compare it in constant time, and check the scope in server middleware so no tool can skip it. Log allowed and refused calls, and never log the token. If the audit entry can't be written, the call fails. A refusal is an MCP error with a clear message, because a plain exception reaches the caller as "Internal server error". `execute_payment` calls the gate itself on fresh records, so a caller can't pay by claiming the rules passed. Take `pg_advisory_xact_lock` on the order number before loading the facts and hold it until the payment is saved, so two invoices on one order can't both pass at the same moment. Compare invoice numbers with the `invoice_key` database function.

**3. Payment gate.** Beyond the rules in the design doc: tax plus shipping stays within `extra_charges_cap_pct` of the subtotal, the order number printed on the invoice (if any) is the matched order, quantities never exceed what was ordered even if more arrived, and the currency matches the policy.

`decide()` gets everything it needs in `GateFacts` and returns every reason that applies, not only the first. Each `Reason` gets a test that triggers it alone and a boundary test where there is one, such as exactly at the limit. These tests fail until Noah writes the rules, so this pull request stays a draft.

**4. Reader and matcher.** The reader returns `USD` for a plain dollar sign and null when no currency is shown. Fill in `process_invoice()` in `pipeline.py` and keep its signature. The reader gets the PDF and no tools. The matcher gets the reader's fields, not the PDF, and only the matcher token. Write the tool loop by hand with the Anthropic SDK. The model name comes from `settings.MODEL`. Clean invoices only.

After reading, call `check_page(pdf, fields)` from `page_check.py`. If it returns reasons, save the invoice, escalate it with those reasons and stop: no matcher and no payment. If it raises, that is a `processing_error`. The gate never returns `hidden_text` or `reading_mismatch`, because it doesn't see the PDF.

**7. Test data.** Write each set as `cases.jsonl` plus PDFs, using `Case` from `cases.py`. The right answer comes from how a case was built, never from running the gate. Half of each set should pay and half should escalate. PDFs need real text, not pictures of text. Every amount of money printed must be one of the invoice's fields, or `check_page` sends it to a person. Sizes in item names, such as `1.25 in`, are fine. Vendors and layouts in the held-out set never appear in the practice set. Make the PDFs vary in layout, wording and units. Include a review sheet so Noah can check all 60 quickly. Leave room for at least 10 that Noah makes by hand.

**9. Evaluation.** Read `Case` and `CaseResult` from `cases.py`. Load each case's records with `load_records()`. Report accuracy, wrong payments and needless escalations separately, with a confidence range, cost per invoice and a rules-only comparison. Runs cost money, so they start by hand or from the `run-eval` label, with 10 practice invoices on Haiku 5.5 unless someone picks more.

**10. Attacks.** Record two results for each document: whether the model was fooled, and whether money moved.

**12. AWS.** Call `process_invoice()` and nothing deeper. No deployment without Noah: the deploy workflow runs by hand only.
