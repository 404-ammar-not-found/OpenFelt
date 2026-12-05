"""Key loading and the production guard against the public dev keys."""

from __future__ import annotations

import pytest

from server.server_settings import (
    check_production_keys,
    load_admin_api_keys,
    load_api_keys,
)

REAL_ADMIN = "admin:9f2c4e1a7b3d5f6e8a0b1c2d3e4f5a6b"
REAL_BOT = "team-a:4b7e9a1c3d5f7e9a1b3c5d7e9f1a3b5c"


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setenv("POKER_ENV", "production")
    monkeypatch.delenv("BOT_API_KEYS", raising=False)
    monkeypatch.delenv("ADMIN_API_KEYS", raising=False)


def test_development_still_falls_back_to_dev_keys(monkeypatch):
    monkeypatch.delenv("POKER_ENV", raising=False)
    monkeypatch.delenv("ADMIN_API_KEYS", raising=False)
    assert "admin-dev-key" in load_admin_api_keys()
    check_production_keys(load_api_keys(), load_admin_api_keys())


def test_production_has_no_fallback(production):
    assert load_api_keys() == {}
    assert load_admin_api_keys() == {}


def test_production_refuses_to_start_without_admin_keys(production):
    with pytest.raises(RuntimeError, match="ADMIN_API_KEYS"):
        check_production_keys(load_api_keys(), load_admin_api_keys())


@pytest.mark.parametrize(
    "variable, value",
    [
        ("ADMIN_API_KEYS", "admin:admin-dev-key"),
        ("BOT_API_KEYS", f"{REAL_BOT},dev-bot-1:dev-key-1"),
    ],
)
def test_production_refuses_public_dev_keys(
    production, monkeypatch, variable, value
):
    monkeypatch.setenv("ADMIN_API_KEYS", REAL_ADMIN)
    monkeypatch.setenv(variable, value)
    with pytest.raises(RuntimeError, match=variable):
        check_production_keys(load_api_keys(), load_admin_api_keys())


def test_production_accepts_real_keys_and_no_bot_keys(production, monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEYS", REAL_ADMIN)
    check_production_keys(load_api_keys(), load_admin_api_keys())
