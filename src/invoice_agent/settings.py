"""Settings read from the environment. Secrets are never written in code."""

import os

# One place to change the model, so tests can compare models fairly.
MODEL = os.environ.get("INVOICE_AGENT_MODEL", "claude-opus-5-6")


def admin_database_url() -> str:
    """The database owner. Used only to set up tables."""
    return os.environ["ADMIN_DATABASE_URL"]


def app_database_url() -> str:
    """The limited account the app runs as. It can't edit the audit log."""
    return os.environ["DATABASE_URL"]


def daily_upload_limit() -> int:
    """How many invoices the public page processes per day, for everyone together."""
    return int(os.environ.get("DAILY_UPLOAD_LIMIT", "10"))
