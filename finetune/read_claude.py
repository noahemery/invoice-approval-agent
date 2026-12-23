"""Read the same invoices with Claude, to compare against. This calls the paid API,
so it reads 10 invoices unless you ask for more.

uv run python read_claude.py --data ../data/practice --out runs/haiku-practice.jsonl
"""

import argparse
import base64
import time
from pathlib import Path

import anthropic
from anthropic.types import ContentBlockParam
from prompt import INSTRUCTIONS, pdf_text
from readings import Reading, append_reading, load_readings, make_reading

from invoice_agent.cases import load_cases
from invoice_agent.models import InvoiceFields


def invoice_block(pdf: bytes, send: str) -> ContentBlockParam:
    if send == "text":
        return {"type": "text", "text": f"<invoice>\n{pdf_text(pdf)}\n</invoice>"}
    return {
        "type": "document",
        "source": {
            "type": "base64",
            "media_type": "application/pdf",
            "data": base64.standard_b64encode(pdf).decode(),
        },
    }


def read_one(
    client: anthropic.Anthropic, model: str, name: str, case_id: str, pdf: bytes, send: str
) -> Reading:
    """One invoice. No fallback model on a refusal, because that would score a different model."""
    started = time.perf_counter()
    response = client.messages.create(
        model=model,
        max_tokens=16000,
        output_config={
            "effort": "medium",
            "format": {
                "type": "json_schema",
                "schema": anthropic.transform_schema(InvoiceFields),
            },
        },
        messages=[
            {
                "role": "user",
                "content": [invoice_block(pdf, send), {"type": "text", "text": INSTRUCTIONS}],
            }
        ],
    )
    texts = [block.text for block in response.content if block.type == "text"]
    finished = response.stop_reason == "end_turn" and bool(texts)
    return make_reading(
        model=name,
        case_id=case_id,
        reply=texts[-1] if finished else None,
        problem=None if finished else f"stopped: {response.stop_reason}",
        seconds=time.perf_counter() - started,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
    )


def read(args: argparse.Namespace, client: anthropic.Anthropic) -> None:
    """An API failure stops the run. Running it again carries on without paying twice."""
    name = f"{args.model} ({args.send})"
    done = load_readings(args.out) if args.out.exists() else []
    if any(reading.model != name for reading in done):
        raise SystemExit(f"{args.out} holds readings from another model")
    finished = {reading.case_id for reading in done}
    for case in load_cases(args.data)[: args.limit]:
        if case.id in finished:
            continue
        pdf = (args.data / case.pdf).read_bytes()
        append_reading(args.out, read_one(client, args.model, name, case.id, pdf, args.send))
        print(f"{case.id} read")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read invoices with Claude.")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--model", default="claude-haiku-5-5", help="Opus costs about 40 times as much per token"
    )
    parser.add_argument("--limit", type=int, default=10, help="read only the first N invoices")
    parser.add_argument(
        "--send",
        choices=["pdf", "text"],
        default="pdf",
        help="the PDF, as the agent does, or the same extracted text the small model gets",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    read(parse_args(), anthropic.Anthropic())
