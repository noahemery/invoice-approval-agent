# Fine-tuned invoice reader

Trains a small open model, [Qwen3.5 4B](https://huggingface.co/Qwen/Qwen3.5-4B), to turn an invoice into the same fields the agent's reader returns. Then it compares that model with Claude on the same invoices.

**Status:** the code runs from start to finish on a tiny stand-in model. No real training run has happened, so there are no results yet.

It is a separate project from the agent because its packages take up about 6 GB.

## Run it

You need an NVIDIA GPU and [uv](https://docs.astral.sh/uv/). The first run downloads the model from Hugging Face.

1. From the repository's main folder, generate the training set. It goes into `data/train/`, and none of its vendors appear in the test sets.

   ```sh
   uv run python -m generator train --count 5000 --seed 1
   ```

2. Do a short trial first. It shows whether the GPU has enough memory, and `seconds_this_session` in `runs/trial/run.json` shows how long the full run would take.

   ```sh
   cd finetune
   uv sync
   uv run python train.py --data ../data/train --out runs/trial --limit 200 --epochs 1
   ```

   If it runs out of memory, add `--batch-size 1`.
3. Train. If it stops partway, run the same command with `--resume`. It carries on from the end of the last full epoch.

   ```sh
   uv run python train.py --data ../data/train --out runs/first
   ```

4. Read the test invoices with each model. The two Claude commands cost money and need `ANTHROPIC_API_KEY`.

   ```sh
   uv run python read_claude.py --data ../data/heldout --model claude-opus-5-6 --out runs/opus.jsonl
   uv run python read_claude.py --data ../data/heldout --model claude-haiku-5-5 --out runs/haiku.jsonl
   uv run python read_local.py --data ../data/heldout --out runs/untrained.jsonl
   uv run python read_local.py --data ../data/heldout --adapter runs/first --out runs/first.jsonl
   ```

5. Compare them. Use what the GPU really costs per hour.

   ```sh
   uv run python compare.py --data ../data/heldout --gpu-dollars-per-hour <price> \
       runs/opus.jsonl runs/haiku.jsonl runs/untrained.jsonl runs/first.jsonl
   ```

Make changes using `data/practice`, and run `data/heldout` only for the final number. Practice scores will look a little better than they should, because that set shares its products and layouts with the training set.

## What the comparison counts

- **Every field right** is the main number. One wrong digit makes the whole invoice wrong.
- **Cost** is tokens times list price for Claude, and reading time times the hourly price for the GPU. Loading the model, idle time and training are extra, so report them next to it.
- **Claude reads the PDF,** as it does in the agent. The small model reads the text inside the PDF. Add `--send text` to `read_claude.py` to give both the same input.

## Limits

- A scanned invoice has no text to extract, so the small model can't read it. It counts as a miss.
- Hidden text in a PDF is extracted too. The payment gate still makes the decision, but this model hasn't been tested on the attack documents.
- Claude's replies are forced into the right shape and the small model's are not. A malformed reply counts as a miss.

## Check it

```sh
uv run mypy && uv run pytest
```
