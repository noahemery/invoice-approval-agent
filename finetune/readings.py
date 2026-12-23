"""One model's attempt at one invoice, saved so models can be compared later."""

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
    input_tokens: int
    output_tokens: int


def make_reading(
    *,
    model: str,
    case_id: str,
    reply: str | None,
    problem: str | None = None,
    seconds: float,
    input_tokens: int,
    output_tokens: int,
) -> Reading:
    """Turn a raw reply into a reading. A reply that doesn't fit the shape counts as a miss."""
    fields = None
    if reply is not None:
        try:
            fields = parse_answer(reply)
        except ValidationError as error:
            problem = f"bad reply: {error.errors()[0]['msg']}"
    return Reading(
        model=model,
        case_id=case_id,
        fields=fields,
        problem=problem,
        seconds=seconds,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def append_reading(path: Path, reading: Reading) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:
        file.write(reading.model_dump_json() + "\n")


def load_readings(path: Path) -> list[Reading]:
    return [Reading.model_validate_json(line) for line in path.read_text().splitlines() if line]
