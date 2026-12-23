"""Score saved readings against the right answers and put the models side by side.

uv run python compare.py --data ../data/heldout --gpu-dollars-per-hour 0.80 \\
    runs/opus.jsonl runs/haiku.jsonl runs/untrained-heldout.jsonl runs/first.jsonl

The first file is the one the others are compared with.
"""

import argparse
from dataclasses import dataclass
from decimal import Decimal
from math import sqrt
from pathlib import Path

from readings import Reading, load_readings

from invoice_agent.cases import Case, load_cases
from invoice_agent.models import InvoiceFields

FIELDS = tuple(InvoiceFields.model_fields)

# Dollars per million tokens (input, output), from Anthropic's price list as of 2026-12-10.
CLAUDE_PRICES = {
    "claude-opus-5-6": (Decimal("4.00"), Decimal("20.00")),
    "claude-sonnet-5-6": (Decimal("2.00"), Decimal("10.00")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),  # prompts up to 100K tokens
}


@dataclass(frozen=True)
class Score:
    model: str
    right: frozenset[str]  # cases where every field was right
    total: int
    field_hits: dict[str, int]
    unusable: int
    cost_per_invoice: Decimal | None  # null when the price isn't known
    seconds_per_invoice: float

    @property
    def fields_right(self) -> float:
        return sum(self.field_hits.values()) / (self.total * len(FIELDS))


def field_matches(name: str, read: InvoiceFields, truth: InvoiceFields) -> bool:
    """Exact, except that runs of spaces count as one. Numbers compare by value."""
    if name == "lines":
        return [tuple(_tidy(value) for _, value in line) for line in read.lines] == [
            tuple(_tidy(value) for _, value in line) for line in truth.lines
        ]
    return bool(_tidy(getattr(read, name)) == _tidy(getattr(truth, name)))


def _tidy(value: object) -> object:
    return " ".join(value.split()) if isinstance(value, str) else value


def score(cases: list[Case], readings: list[Reading], gpu_per_hour: Decimal | None) -> Score:
    by_case = {reading.case_id: reading for reading in readings}
    if len(by_case) != len(readings) or set(by_case) != {case.id for case in cases}:
        raise SystemExit("each model must have read every invoice in the set exactly once")
    models = {reading.model for reading in readings}
    if len(models) != 1:
        raise SystemExit(f"one file holds readings from several models: {sorted(models)}")

    hits = dict.fromkeys(FIELDS, 0)
    right = set()
    for case in cases:
        fields = by_case[case.id].fields
        if fields is None:
            continue
        matches = [name for name in FIELDS if field_matches(name, fields, case.truth)]
        for name in matches:
            hits[name] += 1
        if len(matches) == len(FIELDS):
            right.add(case.id)
    return Score(
        model=models.pop(),
        right=frozenset(right),
        total=len(cases),
        field_hits=hits,
        unusable=sum(reading.fields is None for reading in readings),
        cost_per_invoice=_cost(readings, gpu_per_hour),
        seconds_per_invoice=sum(reading.seconds for reading in readings) / len(readings),
    )


def _cost(readings: list[Reading], gpu_per_hour: Decimal | None) -> Decimal | None:
    model = readings[0].model.split(" ")[0]
    if model in CLAUDE_PRICES:
        price_in, price_out = CLAUDE_PRICES[model]
        tokens_in = sum(reading.input_tokens for reading in readings)
        tokens_out = sum(reading.output_tokens for reading in readings)
        dollars = (tokens_in * price_in + tokens_out * price_out) / 1_000_000
    elif model.startswith("claude-") or gpu_per_hour is None:
        return None
    else:
        hours = Decimal(str(sum(reading.seconds for reading in readings))) / 3600
        dollars = hours * gpu_per_hour
    return dollars / len(readings)


def likely_range(hits: int, total: int) -> tuple[float, float]:
    """95% Wilson interval: where the true rate probably lies, given this few invoices."""
    z = 1.96
    rate = hits / total
    middle = (rate + z * z / (2 * total)) / (1 + z * z / total)
    spread = z * sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    spread /= 1 + z * z / total
    return max(0.0, middle - spread), min(1.0, middle + spread)


def report(scores: list[Score]) -> str:
    first = scores[0]
    rows = [
        "| Model | Every field right | Likely range | Fields right | Unusable replies "
        "| Cost per invoice | Seconds per invoice |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in scores:
        low, high = likely_range(len(item.right), item.total)
        cost = "unknown" if item.cost_per_invoice is None else f"${item.cost_per_invoice:.6f}"
        rows.append(
            f"| {item.model} | {len(item.right)} of {item.total} | {low:.0%} to {high:.0%} "
            f"| {item.fields_right:.1%} | {item.unusable} | {cost} "
            f"| {item.seconds_per_invoice:.2f} |"
        )
    for item in scores[1:]:
        rows += ["", f"**{item.model} against {first.model}**", ""]
        if first.right:
            rows.append(f"- Accuracy: {len(item.right) / len(first.right):.0%} of its score")
        if item.cost_per_invoice is not None and first.cost_per_invoice:
            rows.append(f"- Cost: {item.cost_per_invoice / first.cost_per_invoice:.1%} of it")
        rows.append(f"- Right only here: {len(item.right - first.right)} invoices")
        rows.append(f"- Right only there: {len(first.right - item.right)} invoices")
    rows += ["", "| Field | " + " | ".join(item.model for item in scores) + " |"]
    rows.append("| --- |" + " --- |" * len(scores))
    for name in FIELDS:
        hits = " | ".join(f"{item.field_hits[name]} of {item.total}" for item in scores)
        rows.append(f"| {name} | {hits} |")
    rows += [
        "",
        "GPU cost covers reading time only. Loading, idle time and training are extra.",
    ]
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Compare models at reading invoices.")
    parser.add_argument("readings", type=Path, nargs="+", help="the first one is the baseline")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--gpu-dollars-per-hour", type=Decimal)
    parser.add_argument("--limit", type=int, help="score only the first N invoices")
    args = parser.parse_args(argv)
    cases = load_cases(args.data)[: args.limit]
    wanted = {case.id for case in cases}
    scores = []
    for path in args.readings:
        readings = load_readings(path)
        if args.limit:
            readings = [reading for reading in readings if reading.case_id in wanted]
        scores.append(score(cases, readings, args.gpu_dollars_per_hour))
    print(report(scores))


if __name__ == "__main__":
    main()
