"""Settings read from the environment. Secrets are never written in code."""

import os
from pathlib import Path

from invoice_agent.access import Caller

# One place to change the model. The cheapest one is the default while building. Opus 5.6 is for
# the final comparison, because it costs about 40 times as much.
MODEL = os.environ.get("INVOICE_AGENT_MODEL", "claude-haiku-5-5")


def admin_database_url() -> str:
    """The database owner. Used only to set up tables."""
    return os.environ["ADMIN_DATABASE_URL"]


def app_database_url() -> str:
    """The limited account the app runs as. It can't edit the audit log."""
    return os.environ["DATABASE_URL"]


def caller_token(caller: Caller) -> str:
    return os.environ[f"{caller.name}_TOKEN"]


def daily_upload_limit() -> int:
    """How many invoices the public page processes per day, for everyone together.

    Uploads cost money, so they stay off until someone sets a number.
    """
    return int(os.environ.get("DAILY_UPLOAD_LIMIT", "0"))


def caller_tokens() -> dict[Caller, str]:
    """Only the server needs them all."""
    return {caller: caller_token(caller) for caller in Caller}


def server_url() -> str:
    return os.environ.get("INVOICE_SERVER_URL", "http://127.0.0.1:8000/mcp")


def policy_path() -> Path:
    return Path(os.environ.get("INVOICE_AGENT_POLICY", "config/policy.toml"))
