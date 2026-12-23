"""Read a set of invoices with the small model, before or after training.

uv run python read_local.py --data ../data/heldout --adapter runs/first --out runs/first.jsonl
uv run python read_local.py --data ../data/heldout --out runs/untrained-heldout.jsonl
"""

import argparse
import json
import time
from pathlib import Path
from typing import Any

import torch
from peft import PeftModel
from prompt import pdf_text, render_prompt
from readings import append_reading, make_reading
from train import BASE_MODEL, RUN_FILE, pick_dtype
from transformers import AutoModelForCausalLM, AutoTokenizer

from invoice_agent.cases import Case, load_cases


def refuse_seen_vendors(cases: list[Case], run: dict[str, Any]) -> None:
    """A score on vendors the model trained on would look better than it is."""
    trained_on = {name.casefold() for name in run["vendors"]}
    seen = sorted(
        {
            case.truth.vendor_name
            for case in cases
            if case.truth.vendor_name.casefold() in trained_on
        }
    )
    if seen:
        raise SystemExit(f"{len(seen)} vendors here were in the training data, such as {seen[0]}")


def read(args: argparse.Namespace) -> None:
    cases = load_cases(args.data)
    base, name = args.model, args.model
    if args.adapter:
        run = json.loads((args.adapter / RUN_FILE).read_text())
        refuse_seen_vendors(cases, run)
        base, name = run["base_model"], f"{run['base_model']} + {args.adapter.name}"

    device = "cuda" if torch.cuda.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(base, padding_side="left")
    model = AutoModelForCausalLM.from_pretrained(base, dtype=pick_dtype())
    if args.adapter:
        model = PeftModel.from_pretrained(model, args.adapter).merge_and_unload()
    model.to(device).eval()

    args.out.unlink(missing_ok=True)  # an old file could be from another training run
    for start in range(0, len(cases), args.batch_size):
        batch = cases[start : start + args.batch_size]
        started = time.perf_counter()
        texts = [pdf_text((args.data / case.pdf).read_bytes()) for case in batch]
        inputs = tokenizer(
            [render_prompt(tokenizer, text) for text in texts], return_tensors="pt", padding=True
        ).to(device)
        with torch.inference_mode():
            output = model.generate(
                **inputs,
                max_new_tokens=args.max_new_tokens,
                do_sample=False,
                eos_token_id=tokenizer.eos_token_id,
                pad_token_id=tokenizer.pad_token_id,
            )
        replies = output[:, inputs["input_ids"].shape[1] :].cpu()
        seconds = (time.perf_counter() - started) / len(batch)
        for case, text, prompt_mask, reply in zip(
            batch, texts, inputs["attention_mask"], replies, strict=True
        ):
            append_reading(
                args.out,
                make_reading(
                    model=name,
                    case_id=case.id,
                    reply=tokenizer.decode(reply, skip_special_tokens=True) if text else None,
                    problem=None if text else "no text layer",
                    seconds=seconds,
                    input_tokens=int(prompt_mask.sum()),
                    output_tokens=int((reply != tokenizer.pad_token_id).sum()),
                ),
            )
        print(f"{start + len(batch)} of {len(cases)} read")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read invoices with the small model.")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--adapter", type=Path, help="a trained run; leave out for the base model")
    parser.add_argument("--model", default=BASE_MODEL, help="ignored when --adapter is given")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--max-new-tokens", type=int, default=2048)
    return parser.parse_args(argv)


if __name__ == "__main__":
    read(parse_args())
