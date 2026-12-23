"""Loads the numbers the payment gate uses."""

import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from pydantic import Field

from invoice_agent.models import Money, Shape


class Policy(Shape):
    payment_limit: Annotated[Money, Field(ge=0)]
    price_tolerance_pct: Annotated[Decimal, Field(ge=0, le=100)]
    extra_charges_cap_pct: Annotated[Decimal, Field(ge=0, le=100)]
    currency: str
    split_window_days: Annotated[int, Field(ge=0)]


def load_policy(path: Path) -> Policy:
    return Policy.model_validate(tomllib.loads(path.read_text()))
