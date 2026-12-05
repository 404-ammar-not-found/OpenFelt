"""Self-service /v1/register endpoint."""

import asyncio

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from server.api.routers.bot_registry_routes import register
from server.api.shared_runtime_dependencies import require_player_id
from server.api_request_models import RegisterRequest


def call(name, code="letmein"):
    return asyncio.run(register(RegisterRequest(player_id=name, code=code)))


def status_of(name, code="letmein"):
    with pytest.raises(HTTPException) as err:
        call(name, code)
    return err.value.status_code


def test_disabled_without_code(monkeypatch):
    monkeypatch.delenv("REGISTRATION_CODE", raising=False)
    assert status_of("reg-off") == 403


def test_register_flow(monkeypatch):
    monkeypatch.setenv("REGISTRATION_CODE", "letmein")

    assert status_of("reg-alice", code="wrong") == 403
    with pytest.raises(ValidationError):
        RegisterRequest(player_id="bad name!")

    key = call("reg-alice")["api_key"]
    assert require_player_id(f"Bearer {key}", None) == "reg-alice"

    assert status_of("reg-alice") == 409  # names are one-shot


ADMIN = "Bearer admin-dev-key"


@pytest.fixture
def fresh_store(monkeypatch):
    import server.api.routers.bot_registry_routes as routes
    from server.key_store import KeyStore

    store = KeyStore(":memory:")
    monkeypatch.setattr(routes, "key_store", store)
    monkeypatch.setenv("REGISTRATION_CODE", "letmein")
    monkeypatch.delenv("REGISTRATION_LIMIT", raising=False)
    return store


def detail_of(name, code="letmein"):
    with pytest.raises(HTTPException) as err:
        call(name, code)
    return err.value.status_code, err.value.detail


def set_registration(**fields):
    from server.api.routers.bot_registry_routes import (
        set_registration as route,
    )
    from server.api_request_models import RegistrationSettingsRequest

    request = RegistrationSettingsRequest(**fields)
    return asyncio.run(route(request, authorization=ADMIN))


def test_closed_registration_refuses_new_names(fresh_store):
    set_registration(open=False)
    assert detail_of("reg-closed") == (403, "Registration is closed")
    # A wrong code is told only that, so it learns nothing about state.
    assert detail_of("reg-closed", code="nope")[1] == "Wrong registration code"
    set_registration(open=True)
    assert call("reg-closed")["player_id"] == "reg-closed"


def test_cap_counts_only_self_registered_names(fresh_store):
    from server.api.routers.bot_registry_routes import create_player
    from server.api_request_models import CreatePlayerRequest

    set_registration(limit=2)
    call("reg-cap-1")
    asyncio.run(
        create_player(
            CreatePlayerRequest(player_id="reg-cap-admin"), authorization=ADMIN
        )
    )
    call("reg-cap-2")
    assert detail_of("reg-cap-3") == (403, "Registration is full (2 players)")

    from server.api.routers.bot_registry_routes import get_registration

    status = asyncio.run(get_registration(authorization=ADMIN))
    assert status == {"open": True, "limit": 2, "registered": 2}


def test_registered_keys_are_written_to_the_store(fresh_store):
    key = call("reg-persist")["api_key"]
    assert fresh_store.load_keys()[key] == "reg-persist"


def test_limit_defaults_from_environment(fresh_store, monkeypatch):
    from server.api.routers.bot_registry_routes import get_registration

    monkeypatch.setenv("REGISTRATION_LIMIT", "7")
    status = asyncio.run(get_registration(authorization=ADMIN))
    assert status["limit"] == 7


def test_starting_the_tournament_closes_registration(fresh_store, monkeypatch):
    import server.api.routers.tournament_routes as routes
    from server.api_request_models import TournamentStartRequest

    class FakeTournament:
        async def start(self, players, **settings):
            pass

        def snapshot(self):
            return {"status": "running"}

    monkeypatch.setattr(routes, "tournament", FakeTournament())
    monkeypatch.setattr(routes, "key_store", fresh_store)
    asyncio.run(
        routes.start_tournament(TournamentStartRequest(), authorization=ADMIN)
    )
    assert detail_of("reg-late") == (403, "Registration is closed")


def test_rotating_a_key_persists_and_keeps_counting(fresh_store):
    from server.api.routers.bot_registry_routes import rotate_player_key
    from server.api_request_models import RotatePlayerKeyRequest

    old = call("reg-rotate")["api_key"]
    new = asyncio.run(
        rotate_player_key(
            "reg-rotate", RotatePlayerKeyRequest(), authorization=ADMIN
        )
    )["new_key"]
    assert fresh_store.load_keys() == {new: "reg-rotate"}
    assert old not in fresh_store.load_keys()
    assert fresh_store.count_registered() == 1


class TestAdminChosenKeys:
    """An admin-chosen key must never take over a key already in use."""

    def _create(self, player_id, api_key):
        from server.api.routers.bot_registry_routes import create_player
        from server.api_request_models import CreatePlayerRequest

        request = CreatePlayerRequest(player_id=player_id, api_key=api_key)
        return asyncio.run(create_player(request, authorization=ADMIN))

    def _rotate(self, player_id, api_key):
        from server.api.routers.bot_registry_routes import rotate_player_key
        from server.api_request_models import RotatePlayerKeyRequest

        request = RotatePlayerKeyRequest(api_key=api_key)
        return asyncio.run(
            rotate_player_key(player_id, request, authorization=ADMIN)
        )

    def test_create_refuses_another_players_key(self, fresh_store):
        key = call("keys-owner")["api_key"]
        with pytest.raises(HTTPException) as err:
            self._create("keys-thief", key)
        assert err.value.status_code == 409
        assert require_player_id(f"Bearer {key}", None) == "keys-owner"

    def test_rotate_refuses_another_players_key(self, fresh_store):
        key = call("keys-owner2")["api_key"]
        call("keys-other")
        with pytest.raises(HTTPException) as err:
            self._rotate("keys-other", key)
        assert err.value.status_code == 409
        assert require_player_id(f"Bearer {key}", None) == "keys-owner2"

    def test_admin_key_cannot_become_a_player_key(self, fresh_store):
        with pytest.raises(HTTPException) as err:
            self._create("keys-admin-clash", "admin-dev-key")
        assert err.value.status_code == 409
