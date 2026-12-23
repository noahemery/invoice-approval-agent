import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

START = Path(__file__).parents[1] / "deploy" / "start.py"


def start_with(monkeypatch: pytest.MonkeyPatch, secrets: dict[str, str]) -> ModuleType:
    """deploy/start.py with a pretend AWS that holds these secrets, one per page."""

    def paginate(Path: str, WithDecryption: bool) -> list[dict[str, list[dict[str, str]]]]:
        assert WithDecryption
        return [{"Parameters": [{"Name": f"{Path}/{k}", "Value": v}]} for k, v in secrets.items()]

    client = SimpleNamespace(get_paginator=lambda _: SimpleNamespace(paginate=paginate))
    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=lambda _: client))
    spec = importlib.util.spec_from_file_location("start", START)
    assert spec and spec.loader
    start = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(start)
    return start


def test_every_page_of_secrets_becomes_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    environment: dict[str, str] = {}
    start = start_with(monkeypatch, {"DATABASE_URL": "a", "ANTHROPIC_API_KEY": "b"})
    monkeypatch.setattr(start.os, "environ", environment)
    start.load_secrets("/invoice-agent")
    assert environment == {"DATABASE_URL": "a", "ANTHROPIC_API_KEY": "b"}


def test_the_public_page_refuses_the_owner_login(monkeypatch: pytest.MonkeyPatch) -> None:
    start = start_with(monkeypatch, {"ADMIN_DATABASE_URL": "owner"})
    with pytest.raises(RuntimeError, match="owner"):
        start.load_secrets("/invoice-agent")
