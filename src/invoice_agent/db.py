"""Database setup and connections."""

from importlib.resources import files
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import DictRow, dict_row

APP_ROLE = "invoice_app"


def connect(url: str) -> psycopg.Connection[DictRow]:
    return psycopg.connect(url, row_factory=dict_row)


def set_up(admin_url: str, app_url: str) -> None:
    """Create the limited app account and every table. Safe to run again."""
    app: dict[str, Any] = conninfo_to_dict(app_url)
    if app.get("user") != APP_ROLE or not app.get("password"):
        raise ValueError(f"DATABASE_URL must log in as {APP_ROLE} with a password")
    schema = files("invoice_agent").joinpath("schema.sql").read_text()
    with connect(admin_url) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [APP_ROLE]).fetchone()
        verb = sql.SQL("ALTER" if exists else "CREATE")
        conn.execute(
            sql.SQL("{} ROLE {} LOGIN PASSWORD {}").format(
                verb, sql.Identifier(APP_ROLE), sql.Literal(app["password"])
            )
        )
        conn.execute(schema.encode())
