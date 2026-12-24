"""One model's attempt at one invoice, saved so models can be compared later."""

from decimal import Decimal
from pathlib import Path

from prompt import parse_answer
from pydantic import ValidationError

from invoice_agent.models import InvoiceFields, Shape


class Reading(Shape):
    model: str
    case_id: str
    fields: InvoiceFields | None  # null when the reply couldn't be used
    problem: str | None  # why there are no fields
    seconds: float
    cost_usd: Decimal | None = None  # null for our own GPU, which is paid for by the hour


def make_reading(
    *,
    model: str,
    case_id: str,
    reply: str | None,
    problem: str | None = None,
    seconds: float,
) -> Reading:
    """Turn the small model's raw reply into a reading. One that doesn't fit is a miss."""
    fields = None
    if reply is not None:
        try:
            fields = parse_answer(reply)
        except ValidationError as error:
            problem = f"bad reply: {error.errors()[0]['msg']}. It said: {reply}"
    return Reading(
        model=model,
        case_id=case_id,
        fields=fields,
        problem=problem,
        seconds=seconds,
    )


def append_reading(path: Path, reading: Reading) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(reading.model_dump_json() + "\n")


def load_readings(path: Path) -> list[Reading]:
    return [
        Reading.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").split("\n")  # splitlines() also splits replies
        if line
    ]
