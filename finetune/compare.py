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
from invoice_agent.models import InvoiceFields, InvoiceLine

FIELDS = tuple(InvoiceFields.model_fields)
KEEP_CLOSED = {"dev2", "final", "heldout"}  # studying these would spoil them as a fair test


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
    billed = [reading.cost_usd for reading in readings if reading.cost_usd is not None]
    if billed:
        return sum(billed, Decimal(0)) / len(readings)
    if gpu_per_hour is None:
        return None
    hours = Decimal(str(sum(reading.seconds for reading in readings))) / 3600
    return hours * gpu_per_hour / len(readings)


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


def misses(cases: list[Case], readings: list[Reading]) -> str:
    """What each wrong field said, next to the right answer. This is how gaps in training show."""
    by_case = {reading.case_id: reading for reading in readings}
    found = []
    for case in cases:
        reading = by_case[case.id]
        if reading.fields is None:
            found.append(f"{case.id} unusable | {reading.problem}")
            continue
        for name in FIELDS:
            if field_matches(name, reading.fields, case.truth):
                continue
            read, right = getattr(reading.fields, name), getattr(case.truth, name)
            if name == "lines":
                size = f"{len(read)} of {len(right)} lines"
                extra, missing = _only_in(read, right), _only_in(right, read)
                found.append(f"{case.id} {size} | read {extra} | right {missing}")
            else:
                found.append(f"{case.id} {name} | read {read} | right {right}")
    return "\n".join(found)


def _only_in(some: list[InvoiceLine], others: list[InvoiceLine]) -> list[str]:
    """The first two lines that the other list doesn't have, short enough to skim."""
    known = [tuple(_tidy(value) for _, value in line) for line in others]
    extra = [
        " ; ".join(f"{value:f}" if isinstance(value, Decimal) else str(value) for _, value in line)
        for line in some
        if tuple(_tidy(value) for _, value in line) not in known
    ]
    return extra[:2]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Compare models at reading invoices.")
    parser.add_argument("readings", type=Path, nargs="+", help="the first one is the baseline")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--gpu-dollars-per-hour", type=Decimal)
    parser.add_argument("--limit", type=int, help="score only the first N invoices")
    parser.add_argument("--misses", action="store_true", help="also list what the last file missed")
    args = parser.parse_args(argv)
    if args.misses and args.data.resolve().name in KEEP_CLOSED:
        raise SystemExit(f"{args.data} is only for scores, so its misses stay closed")
    cases = load_cases(args.data)[: args.limit]
    wanted = {case.id for case in cases}
    scores = []
    for path in args.readings:
        readings = load_readings(path)
        if args.limit:
            readings = [reading for reading in readings if reading.case_id in wanted]
        scores.append(score(cases, readings, args.gpu_dollars_per_hour))
    print(report(scores))
    if args.misses:
        print(f"\nMisses of {scores[-1].model}\n\n{misses(cases, readings)}")


if __name__ == "__main__":
    main()
