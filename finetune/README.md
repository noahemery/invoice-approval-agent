# Fine-tuned invoice reader

Trains a small open model, [Qwen3.5 4B](https://huggingface.co/Qwen/Qwen3.5-4B), to turn an invoice into the same fields the agent's reader returns. Then it compares that model with Claude on the same invoices.

**Status:** the code runs from start to finish with the real Qwen3.5 0.8B, a smaller version, on 13 training invoices. No full training run has happened, so there are no results yet.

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

   The log may say that `flash-linear-attention` is missing. The results are still right, but reading and training are slower. Adding it is worth a try before measuring cost: put `--with 'flash-linear-attention[cuda]'` after `uv run`. This hasn't been tested, because it needs a GPU.
3. Train. If it stops partway, run the same command with `--resume`. It carries on from the end of the last full epoch.

   ```sh
   uv run python train.py --data ../data/train --out runs/first
   ```

4. Try the comparison on 10 practice invoices and read the results. `read_claude.py` costs money and needs `ANTHROPIC_API_KEY`. It uses Haiku 5.5, reads 10 invoices and stops at $1 unless you ask for more. Use what the GPU really costs per hour.

   ```sh
   uv run python read_claude.py --data ../data/practice --out runs/haiku-practice.jsonl
   uv run python read_local.py --data ../data/practice --adapter runs/first --out runs/first-practice.jsonl
   uv run python compare.py --data ../data/practice --limit 10 --gpu-dollars-per-hour <price> \
       runs/haiku-practice.jsonl runs/first-practice.jsonl
   ```

5. Run the final comparison once, when everything else is settled. Opus costs about 40 times as much per token as Haiku.

   ```sh
   uv run python read_claude.py --data ../data/heldout --limit 60 --model claude-opus-5-6 --out runs/opus.jsonl
   uv run python read_claude.py --data ../data/heldout --limit 60 --out runs/haiku.jsonl
   uv run python read_local.py --data ../data/heldout --out runs/untrained.jsonl
   uv run python read_local.py --data ../data/heldout --adapter runs/first --out runs/first.jsonl
   uv run python compare.py --data ../data/heldout --gpu-dollars-per-hour <price> \
       runs/opus.jsonl runs/haiku.jsonl runs/untrained.jsonl runs/first.jsonl
   ```

Make changes using `data/practice`, and run `data/heldout` only for the final number. Practice scores will look a little better than they should, because that set shares its products and layouts with the training set.

## What the comparison counts

- **Every field right** is the main number. One wrong digit makes the whole invoice wrong.
- **Cost** is what the calls cost at list price for Claude, and reading time times the hourly price for the GPU. Loading the model, idle time and training are extra, so report them next to it.
- **Claude is scored as the agent uses it:** the same reader, prompt and PDF. The small model has its own prompt and sees only the text inside the PDF.

## Limits

- A scanned invoice has no text to extract, so the small model can't read it. It counts as a miss.
- Hidden text in a PDF is extracted too. The payment gate still makes the decision, but this model hasn't been tested on the attack documents.
- Claude's replies are forced into the right shape and the small model's are not. A malformed reply counts as a miss.
- Claude may decline an unclear invoice. That counts as a miss too, though in the agent it safely sends the invoice to a person.

## Check it

```sh
uv run mypy && uv run pytest
```
