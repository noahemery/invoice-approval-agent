"""Teach a small open model to read invoices, by training a LoRA adapter on generated ones.

uv run python train.py --data ../data/train --out runs/first
"""

import argparse
import json
import random
import re
import time
from pathlib import Path
from typing import Any

import torch
from datasets import Dataset
from peft import LoraConfig
from prompt import answer, pdf_text, render_prompt
from transformers import AutoModelForCausalLM, AutoTokenizer
from trl import SFTConfig, SFTTrainer

from invoice_agent.cases import Case, load_cases

BASE_MODEL = "Qwen/Qwen3.5-2B"  # the largest one that trains on an 8 GB card
NEVER_TRAIN_ON = {"heldout", "practice", "attacks", "dev", "dev2", "final"}
RUN_FILE = "run.json"
COMPANY_ENDINGS = {"and", "co", "company", "corp", "corporation", "inc", "llc", "ltd"}


def require_gpu(cpu_is_fine: bool) -> None:
    """Without this, a wrong driver or package would mean days of slow work and no error."""
    if not torch.cuda.is_available() and not cpu_is_fine:
        raise SystemExit(
            "PyTorch can't find an NVIDIA GPU. See the setup steps in finetune/README.md."
        )


def pick_dtype() -> torch.dtype:
    ready = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    return torch.bfloat16 if ready else torch.float32


def load_model(name: str) -> Any:
    # On a GPU, Transformers would download a speed-up that crashes without the `triton` package.
    return AutoModelForCausalLM.from_pretrained(name, dtype=pick_dtype(), use_kernels=False)


def load_training_cases(folder: Path) -> list[Case]:
    if folder.resolve().name in NEVER_TRAIN_ON:
        raise SystemExit(f"{folder} is for testing, so it can't be used for training")
    return load_cases(folder)


def vendor_key(name: str) -> str:
    """One key for the ways a name gets printed: "Birch & Co., Inc." and "BIRCH AND CO"."""
    words = re.findall(r"\w+", name.casefold().replace("&", " and "))
    while len(words) > 1 and words[-1] in COMPANY_ENDINGS:
        words.pop()
    return "".join(words)


def split_by_vendor(
    cases: list[Case], check_share: float, seed: int
) -> tuple[list[Case], list[Case]]:
    """Hold back whole vendors, so the check measures new vendors and not remembered ones."""
    vendors = sorted({vendor_key(case.truth.vendor_name) for case in cases})
    if len(vendors) < 2:
        raise SystemExit("training needs at least two vendors, one of them to check against")
    random.Random(seed).shuffle(vendors)
    held_back = set(vendors[: max(1, round(len(vendors) * check_share))])
    train = [case for case in cases if vendor_key(case.truth.vendor_name) not in held_back]
    check = [case for case in cases if vendor_key(case.truth.vendor_name) in held_back]
    return train, check


def build_examples(
    cases: list[Case], folder: Path, tokenizer: Any, max_tokens: int
) -> list[dict[str, str]]:
    """Prompt and answer pairs. Stops rather than silently cutting an invoice short."""
    examples, unusable = [], []
    for case in cases:
        text = pdf_text((folder / case.pdf).read_bytes())
        example = {
            "prompt": render_prompt(tokenizer, text),
            "completion": answer(case.truth) + tokenizer.eos_token,
        }
        size = len(tokenizer(example["prompt"] + example["completion"])["input_ids"])
        if not text:
            unusable.append(f"{case.id} has no text layer")
        elif size > max_tokens:
            unusable.append(f"{case.id} is {size} tokens")
        examples.append(example)
    if unusable:
        raise SystemExit(
            f"{len(unusable)} of {len(cases)} invoices can't be used, starting with "
            f"{unusable[:3]}. Fix the data or raise --max-tokens (now {max_tokens})."
        )
    return examples


def train(args: argparse.Namespace) -> None:
    require_gpu(args.cpu)
    cases = load_training_cases(args.data)
    if args.limit:
        cases = cases[: args.limit]
    train_cases, check_cases = split_by_vendor(cases, args.check_share, args.seed)

    tokenizer = AutoTokenizer.from_pretrained(args.model)
    model = load_model(args.model)
    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=Dataset.from_list(
            build_examples(train_cases, args.data, tokenizer, args.max_tokens)
        ),
        eval_dataset=Dataset.from_list(
            build_examples(check_cases, args.data, tokenizer, args.max_tokens)
        ),
        peft_config=LoraConfig(
            r=args.rank,
            lora_alpha=args.rank * 2,
            target_modules="all-linear",
            task_type="CAUSAL_LM",
        ),
        args=SFTConfig(
            output_dir=str(args.out / "checkpoints"),
            num_train_epochs=args.epochs,
            learning_rate=args.learning_rate,
            per_device_train_batch_size=args.batch_size,
            per_device_eval_batch_size=args.batch_size,
            gradient_accumulation_steps=args.accumulate,
            max_length=None,  # lengths were checked above
            bf16=pick_dtype() is torch.bfloat16,
            # Keep the version that did best on the vendors held back.
            eval_strategy="steps",
            save_strategy="steps",
            eval_steps=0.25,  # after each quarter of the run
            save_steps=0.25,
            save_total_limit=2,
            load_best_model_at_end=True,
            metric_for_best_model="eval_loss",
            logging_steps=10,
            report_to="none",
            seed=args.seed,
        ),
    )
    started = time.perf_counter()
    trainer.train(resume_from_checkpoint=args.resume)
    seconds = time.perf_counter() - started
    peak_gb = torch.cuda.max_memory_reserved() / 1024**3 if torch.cuda.is_available() else 0.0
    trainer.save_model(str(args.out))
    tokenizer.save_pretrained(str(args.out))
    unfinished = args.out / f"{RUN_FILE}.part"
    unfinished.write_text(
        json.dumps(
            {
                "base_model": args.model,
                "settings": {key: str(value) for key, value in vars(args).items()},
                "train_cases": len(train_cases),
                "check_cases": len(check_cases),
                # The reading script uses this to refuse a test set the model has seen vendors from.
                "vendors": sorted({case.truth.vendor_name for case in cases}),
                "seconds_this_session": round(seconds),
                "peak_gpu_gb": round(peak_gb, 1),
                "resumed": args.resume,
                "log": trainer.state.log_history,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    unfinished.replace(args.out / RUN_FILE)  # so a crash can't leave half a file
    print(f"Saved the adapter to {args.out}")
    print(f"Took {seconds / 60:.1f} minutes and used up to {peak_gb:.1f} GB of GPU memory")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train a LoRA adapter to read invoices.")
    parser.add_argument("--data", type=Path, required=True, help="folder with cases.jsonl and pdfs")
    parser.add_argument("--out", type=Path, required=True, help="where the adapter goes")
    parser.add_argument("--model", default=BASE_MODEL)
    parser.add_argument("--limit", type=int, help="use only the first N invoices, for a trial run")
    parser.add_argument("--epochs", type=float, default=3)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    parser.add_argument("--batch-size", type=int, default=1, help="invoices on the GPU at once")
    parser.add_argument("--accumulate", type=int, default=4, help="batches per weight update")
    parser.add_argument("--rank", type=int, default=16, help="size of the adapter")
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--check-share", type=float, default=0.05, help="vendors held back")
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--resume", action="store_true", help="carry on from the last checkpoint")
    parser.add_argument("--cpu", action="store_true", help="run without a GPU, for tests")
    return parser.parse_args(argv)


if __name__ == "__main__":
    train(parse_args())
