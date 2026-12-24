# 13. Fine-tuned small model

## What it does

It trains a small open model to do one job: copy the fields off an invoice. It learns from generated invoices whose right answers are already known. A comparison script then scores it next to Claude on accuracy, cost and speed.

## Follow one example

1. Start in `finetune/prompt.py`. `pdf_text()` pulls the text out of a PDF, and `render_prompt()` wraps it in the instructions.
2. `answer()` in the same file writes the reply the model should give. `10.000` and `10` both become `"10"`, so there is one right way to write each number.
3. Open `build_examples()` in `train.py`. It pairs each prompt with its answer.
4. In `train()`, `LoraConfig` adds the small trainable part and `SFTTrainer` runs the training. Only the answer counts toward the loss, which is the number training tries to lower. The model isn't graded on repeating the invoice.
5. `read_local.py` asks the trained model to read new invoices, and `compare.py` scores what it wrote.

## What happened

| Every field right | Before training | After training | Claude Haiku 5.5 |
| --- | --- | --- | --- |
| 50 practice invoices, same layouts as training | 23 | 49 | 49 |
| 60 held-out invoices, new layouts and vendors | 27 | 42 | 46 |

Training taught the model a real skill, because it also improved on invoices unlike the ones it studied. It improved much less there, though. All 5,000 training invoices share four layouts, which is the likely reason. The practice score alone would have hidden this.

## Why it's built this way

- **LoRA instead of training the whole model.** The original weights stay frozen, and training adjusts small extra matrices beside them. That takes far less memory, and the result is a small file. Full training can change more, but copying fields is a narrow job.
- **Whole vendors are held back.** If the same vendor were in both training and testing, the model could score well by remembering a layout. `train.py` checks itself on vendors it didn't train on, and `read_local.py` refuses a test set that shares a vendor with training.
- **A 2B model, not 4B.** The number is roughly how many billions of weights it has. Training 2B works on an 8 GB gaming card at normal precision, though it borrowed some of the computer's own memory. The alternative was squeezing 4B in with 4-bit weights, which Qwen3.5 handles poorly.
- **Haiku is in the comparison.** Its list price is 2.5% of Opus's, so beating Opus on cost alone proves little.

## Break it

In `split_by_vendor()` in `finetune/train.py`, change the `train = ...` line to `train = cases`. The model now trains on the vendors it is checked against. Run `uv run pytest tests/test_training.py` inside `finetune/`. `test_the_check_uses_vendors_the_model_never_saw` should fail.
