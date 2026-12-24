# Fine-tuned invoice reader

Trains a small open model, [Qwen3.5](https://huggingface.co/Qwen/Qwen3.5-2B), to turn an invoice into the same fields the agent's reader returns. Then it compares that model with Claude on the same invoices.

**Status:** round 1 is done. Qwen3.5 2B trained for 6 hours on a set of 5,000 made-up invoices, on a home RTX 3060 Ti. Those invoices shared four layouts. Round 2 trains on 600 and has no results yet.

## Round 1 results

These are the 60 held-out invoices, with vendors and layouts that aren't in the training set. Each model read them once. An invoice counts only if every field is right.

| Model | Every field right | Likely range |
| --- | --- | --- |
| Qwen3.5 2B before training | 27 of 60 (45%) | 33% to 58% |
| **Qwen3.5 2B after training** | **42 of 60 (70%)** | 57% to 80% |
| Claude Haiku 5.5, [as the agent uses it](https://github.com/noahemery/invoice-approval-agent/actions/runs/51264667264) | 46 of 60 (77%) | 65% to 86% |

- **Training helped.** The trained model got 20 invoices right that the untrained one missed, and missed 5 that it got right.
- **Claude scored higher, but 60 invoices are too few to be sure it's better.** The ranges overlap.
- **It doesn't carry over well to new layouts.** On 50 practice invoices, which share their four layouts with the training set, it got 49 right, up from 23. Claude also got [49](https://github.com/noahemery/invoice-approval-agent/actions/runs/51261479440) there.
- **The two scores were counted by different scripts.** `compare.py` ignores extra spaces inside a field and the agent's report doesn't, so Claude's score could be slightly low.
- **The right answers still need a check by hand,** as the main README says.

This set is now used up for this model. Changing the model because of this result and scoring it here again wouldn't be a fair test.

### What reading costs

Reading is one of the agent's two model steps. Its cost on the held-out set wasn't recorded separately, so this is an estimate.

| | Per invoice | Where it comes from |
| --- | --- | --- |
| Claude Haiku 5.5 | about $0.0005 or more | [One easy invoice](https://github.com/noahemery/invoice-approval-agent/actions/runs/51239639716): 3,634 tokens in, 372 out. Reading and matching a held-out invoice cost $0.0027 on average. |
| Trained Qwen3.5 2B | $0.0001 to $0.0004 | 3.58 seconds on an RTX 3060 Ti, at [$0.09](https://getdeploying.com/gpus/nvidia-rtx-3060-ti) to [$0.38](https://computeprices.com/providers/vast/gpus/rtx-3060-ti) an hour to rent one (December 23, 2026) |

The GPU figure assumes it's busy all the time. One that sits idle costs more per invoice than Claude, so the small model only saves money at high volume.

It is a separate project from the agent because its packages take up about 6 GB.

## Which model for which GPU

| GPU memory | Model | Why |
| --- | --- | --- |
| 8 GB, such as an RTX 3060 Ti | Qwen3.5 2B, the default | The weights take 3.5 GB. The full run asked for 13.9 GB, see below |
| 16 GB or more | Qwen3.5 4B, with `--model Qwen/Qwen3.5-4B` | Needs about 10 GB |

The 4B figure is [Unsloth's](https://unsloth.ai/docs/zh/mo-xing/qwen3.5/fine-tune.md), for its own training tool. The 2B model used more here than the 5 GB listed there, so expect the same of 4B. On the 8 GB card, the full run asked for 13.9 GB and still finished, probably because Windows lends the GPU some of the computer's own memory. On Linux it might run out instead. The weights alone take 3.5 GB for 2B and 7.8 GB for 4B. Squeezing the 4B model into 8 GB would take 4-bit training, which the same page advises against for Qwen3.5 because it loses too much accuracy.

## Run a whole round

After the setup in step 1 below, one command makes 7,500 training invoices, trains, and scores the result on `data/dev` and `data/practice`:

```sh
uv run python run_round.py --out runs/second
```

If it stops, run it again and it carries on from the last full pass over the invoices. A stop during the first pass, about 3.5 hours, starts training over. Everything it prints is also in `runs/second/log.txt`. On an RTX 3060 Ti, expect about 7 hours, going by round 1. It trains for two passes over 7,500 invoices instead of three over 5,000: the same amount of training, on more variety.

`data/final` is for one score per finished model, so the command leaves it alone.

## Run it step by step

You need an NVIDIA GPU, a current driver and [uv](https://docs.astral.sh/uv/). `nvidia-smi` should list the card. The first run downloads the model from Hugging Face, about 5 GB for the 2B one. Allow 20 GB of disk space in total.

1. Set up from the repository's main folder. The second command makes the training invoices, and none of their vendors appear in the test sets.

   ```sh
   git switch overnight
   uv run python -m generator train --count 5000 --seed 1
   cd finetune
   uv sync
   ```

   **On Windows only,** keep the repository in a folder with a short path, such as `C:\code`. Some package files otherwise pass Windows' 260-character limit, and Python reports them as missing. Then swap in the PyTorch build that can use the GPU, and stop uv from swapping it back. Set the variable again in each new PowerShell window.

   ```powershell
   uv pip install --reinstall torch==2.16.0 --index-url https://download.pytorch.org/whl/cu132
   $env:UV_NO_SYNC = "1"
   ```

2. Do a short trial. Close games and other programs that use the GPU first.

   ```sh
   uv run python train.py --data ../data/train --out runs/trial --limit 200 --epochs 1
   ```

   The last line shows the minutes and GPU memory it took. The full run is 75 times as much training, so multiply the minutes by 75. If it runs out of memory, add `--model Qwen/Qwen3.5-0.8B`.

3. See how well the untrained model reads before spending hours on training. If it already gets nearly every invoice right, training on this set has little to add.

   ```sh
   uv run python read_local.py --data ../data/practice --out runs/untrained-practice.jsonl
   uv run python compare.py --data ../data/practice --gpu-dollars-per-hour <price> runs/untrained-practice.jsonl
   ```

4. Train. Keep the computer from going to sleep. If it stops partway, run the same command with `--resume`. It carries on from the end of the last full epoch, and there are three.

   ```sh
   uv run python train.py --data ../data/train --out runs/first
   ```

   The log may say that `flash-linear-attention` is missing. The results are still right, but reading and training are slower.

5. Try the comparison on 10 practice invoices and read the results. `read_claude.py` costs money and needs `ANTHROPIC_API_KEY`. It uses Haiku 5.5, reads 10 invoices and stops at $1 unless you ask for more. Use what the GPU really costs per hour.

   ```sh
   uv run python read_claude.py --data ../data/practice --out runs/haiku-practice.jsonl
   uv run python read_local.py --data ../data/practice --adapter runs/first --out runs/first-practice.jsonl
   uv run python compare.py --data ../data/practice --limit 10 --gpu-dollars-per-hour <price> \
       runs/haiku-practice.jsonl runs/first-practice.jsonl
   ```

6. Run the final comparison once, when everything else is settled. Opus costs about 40 times as much per token as Haiku.

   ```sh
   uv run python read_claude.py --data ../data/final --limit 200 --model claude-opus-5-6 --out runs/opus.jsonl
   uv run python read_claude.py --data ../data/final --limit 200 --out runs/haiku.jsonl
   uv run python read_local.py --data ../data/final --out runs/untrained.jsonl
   uv run python read_local.py --data ../data/final --adapter runs/first --out runs/first.jsonl
   uv run python compare.py --data ../data/final --gpu-dollars-per-hour <price> \
       runs/opus.jsonl runs/haiku.jsonl runs/untrained.jsonl runs/first.jsonl
   ```

Try changes out on `data/dev`. A model trained on the round 1 invoices scores too well on `data/practice`, because the two shared layouts and products. The current training set shares neither.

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
