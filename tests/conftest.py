import os
from collections.abc import Iterator

import psycopg
import pytest
from psycopg.rows import DictRow

from invoice_agent import db


@pytest.fixture(scope="session")
def database() -> tuple[str, str]:
    """Admin and app addresses for a test database whose tables exist."""
    admin, app = os.environ["ADMIN_DATABASE_URL"], os.environ["DATABASE_URL"]
    db.set_up(admin, app)
    return admin, app


@pytest.fixture
def admin_conn(database: tuple[str, str]) -> Iterator[psycopg.Connection[DictRow]]:
    """Database owner. Everything a test does is undone afterwards."""
    with db.connect(database[0]) as conn:
        yield conn
        conn.rollback()


@pytest.fixture
def app_conn(database: tuple[str, str]) -> Iterator[psycopg.Connection[DictRow]]:
    """The limited account the app uses. Everything a test does is undone afterwards."""
    with db.connect(database[1]) as conn:
        yield conn
        conn.rollback()
