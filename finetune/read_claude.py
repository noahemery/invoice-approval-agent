"""Read the same invoices with Claude, to compare against, using the agent's own reader.
This calls the paid API, so it reads 10 invoices and spends at most $1 unless you ask for more.

uv run python read_claude.py --data ../data/practice --out runs/haiku-practice.jsonl
"""

import argparse
import asyncio
import time
from decimal import Decimal
from pathlib import Path

from anthropic import AsyncAnthropic
from readings import Reading, append_reading, load_readings

from invoice_agent import settings
from invoice_agent.cases import load_cases
from invoice_agent.llm import PRICES, Claude, ModelError
from invoice_agent.reader import read_invoice


async def read_one(client: AsyncAnthropic, case_id: str, pdf: bytes) -> Reading:
    """One invoice. A reply the agent would reject is a miss, and is still billed."""
    claude = Claude(client)
    fields, problem = None, None
    started = time.perf_counter()
    try:
        fields = await read_invoice(claude, pdf)
    except (ModelError, ValueError) as error:  # ValueError includes a reply of the wrong shape
        problem = f"{type(error).__name__}: {error}"
    return Reading(
        model=settings.MODEL,
        case_id=case_id,
        fields=fields,
        problem=problem,
        seconds=time.perf_counter() - started,
        cost_usd=claude.cost_usd,
    )


async def read(args: argparse.Namespace, client: AsyncAnthropic) -> None:
    """An API failure stops the run. Running it again carries on without paying twice."""
    if args.model not in PRICES:
        raise SystemExit(f"add the price of {args.model} to PRICES in llm.py first")
    settings.MODEL = args.model  # the agent's one place to choose a model
    done = load_readings(args.out) if args.out.exists() else []
    if any(reading.model != args.model for reading in done):
        raise SystemExit(f"{args.out} holds readings from another model")
    finished = {reading.case_id for reading in done}
    spent = sum((reading.cost_usd or Decimal(0) for reading in done), Decimal(0))
    for case in load_cases(args.data)[: args.limit]:
        if case.id in finished:
            continue
        # Checked before each invoice, so a run can go over by what one invoice costs.
        if spent >= args.max_cost:
            raise SystemExit(
                f"Stopped at ${spent:.4f}, the limit for {args.out}. "
                "To carry on, run it again with a higher --max-cost."
            )
        reading = await read_one(client, case.id, (args.data / case.pdf).read_bytes())
        append_reading(args.out, reading)
        spent += reading.cost_usd or Decimal(0)
        print(f"{case.id} read, ${spent:.4f} so far")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read invoices with Claude.")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--model", default="claude-haiku-5-5", help="Opus costs about 40 times as much per token"
    )
    parser.add_argument("--limit", type=int, default=10, help="read only the first N invoices")
    parser.add_argument(
        "--max-cost", type=Decimal, default=Decimal("1.00"), help="most dollars to spend on --out"
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    asyncio.run(read(parse_args(), AsyncAnthropic()))
