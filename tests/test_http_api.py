"""HTTP boundary: who may call what, and what each caller may see."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from server.api import shared_runtime_dependencies as deps
from server.api.fastapi_application import app

PLAYERS = {"key-http-alice": "http-alice", "key-http-bob": "http-bob"}
ADMIN = {"key-http-admin": "http-admin"}


def auth(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture
def client():
    deps.api_keys.update(PLAYERS)
    deps.admin_api_keys.update(ADMIN)
    deps.games._matches.clear()
    try:
        yield TestClient(app)
    finally:
        deps.games._matches.clear()
        for key in PLAYERS:
            deps.api_keys.pop(key, None)
        for key in ADMIN:
            deps.admin_api_keys.pop(key, None)


@pytest.fixture
def match_id(client):
    """A running heads-up match; alice is the button and acts first."""
    created = client.post(
        "/v1/matches",
        json={
            "player_ids": ["http-alice", "http-bob"],
            "wait_for_players": False,
            "turn_timeout_seconds": 120,
        },
        headers=auth("key-http-admin"),
    )
    assert created.status_code == 200
    match_id = created.json()["match_id"]
    started = client.post(
        f"/v1/matches/{match_id}/start", headers=auth("key-http-admin")
    )
    assert started.json()["status"] == "running"
    yield match_id
    deps.games._matches.pop(match_id, None)


def hole_cards(state: dict) -> dict:
    return {
        p["id"]: p["hole_cards"] for p in state["players"] if "hole_cards" in p
    }


def all_hole_codes(client, match_id) -> set:
    full = client.get(
        f"/v1/matches/{match_id}/full-state", headers=auth("key-http-admin")
    ).json()["state"]
    return {code for p in full["players"] for code in p["hole_cards"]}


class TestAuthentication:
    @pytest.mark.parametrize(
        "headers",
        [
            {},
            {"Authorization": "Bearer key-http-alice"},  # player, not admin
            {"Authorization": "Bearer nope"},
            {"Authorization": "key-http-admin"},  # missing Bearer scheme
            {"Authorization": "Basic key-http-admin"},  # wrong scheme
        ],
        ids=["none", "player-key", "unknown-key", "no-scheme", "basic"],
    )
    def test_admin_routes_refuse_non_admins(self, client, headers):
        response = client.post(
            "/v1/matches",
            json={"player_ids": ["http-alice", "http-bob"]},
            headers=headers,
        )
        assert response.status_code == 401

    def test_admin_key_header_is_accepted(self, client):
        response = client.get(
            "/v1/admin/players", headers={"X-Admin-Key": "key-http-admin"}
        )
        assert response.status_code == 200

    @pytest.mark.parametrize(
        "headers",
        [
            {"Authorization": "Bearer key-http-alice"},
            {"Authorization": "bearer   key-http-alice  "},
            {"X-Api-Key": "key-http-alice"},
        ],
        ids=["bearer", "loose-bearer", "x-api-key"],
    )
    def test_player_identity_comes_from_the_key(self, client, headers):
        response = client.get("/v1/me", headers=headers)
        assert response.json() == {"player_id": "http-alice"}

    def test_admin_key_is_not_a_player_key(self, client):
        response = client.get("/v1/me", headers=auth("key-http-admin"))
        assert response.status_code == 401

    def test_bot_list_never_exposes_keys(self, client):
        body = client.get("/v1/bots").text
        assert "http-alice" in body
        assert "key-http-alice" not in body


class TestStateVisibility:
    def test_player_sees_only_their_own_hole_cards(self, client, match_id):
        state = client.get(
            f"/v1/matches/{match_id}", headers=auth("key-http-bob")
        ).json()["state"]

        cards = hole_cards(state)
        assert list(cards) == ["http-bob"]
        assert len(cards["http-bob"]) == 2

    def test_spectator_sees_no_hole_cards(self, client, match_id):
        state = client.get(f"/v1/matches/{match_id}").json()["state"]
        assert hole_cards(state) == {}

    def test_unknown_key_is_refused_not_downgraded(self, client, match_id):
        response = client.get(f"/v1/matches/{match_id}", headers=auth("x"))
        assert response.status_code == 401

    def test_query_parameter_cannot_choose_the_viewer(self, client, match_id):
        state = client.get(
            f"/v1/matches/{match_id}",
            params={"viewer_id": "http-alice", "player_id": "http-alice"},
        ).json()["state"]
        assert hole_cards(state) == {}

    def test_undealt_board_cards_stay_hidden(self, client, match_id):
        state = client.get(f"/v1/matches/{match_id}").json()["state"]
        assert (state["street"], state["board"]) == ("preflop", [])

    def test_only_the_actor_is_told_their_options(self, client, match_id):
        alice = client.get(
            f"/v1/matches/{match_id}", headers=auth("key-http-alice")
        ).json()["state"]
        bob = client.get(
            f"/v1/matches/{match_id}", headers=auth("key-http-bob")
        ).json()["state"]

        assert alice["current_player_id"] == "http-alice"
        assert alice["legal_actions"] == ["fold", "call", "raise_to"]
        assert "legal_actions" not in bob

    def test_full_state_is_admin_only(self, client, match_id):
        response = client.get(
            f"/v1/matches/{match_id}/full-state",
            headers=auth("key-http-alice"),
        )
        assert response.status_code == 401

    def test_public_event_log_never_contains_hole_cards(
        self, client, match_id
    ):
        secret = all_hole_codes(client, match_id)
        client.post(
            f"/v1/matches/{match_id}/actions/self",
            json={"action": "call"},
            headers=auth("key-http-alice"),
        )
        client.post(
            f"/v1/matches/{match_id}/actions/self",
            json={"action": "check"},
            headers=auth("key-http-bob"),
        )
        log = client.get(f"/v1/matches/{match_id}/events").text

        assert len(secret) == 4
        assert not [code for code in secret if f'"{code}"' in log]


class TestActions:
    def test_action_is_taken_as_the_key_holder(self, client, match_id):
        # Bob's key cannot act on alice's turn, whatever the body says.
        response = client.post(
            f"/v1/matches/{match_id}/actions/self",
            json={"action": "fold", "player_id": "http-alice"},
            headers=auth("key-http-bob"),
        )
        assert response.status_code == 400
        assert "not your turn" in response.json()["detail"]

    def test_legal_action_advances_the_turn(self, client, match_id):
        response = client.post(
            f"/v1/matches/{match_id}/actions/self",
            json={"action": "call"},
            headers=auth("key-http-alice"),
        )
        state = client.get(f"/v1/matches/{match_id}").json()["state"]

        assert response.json() == {"ok": True}
        assert state["current_player_id"] == "http-bob"
        assert state["pot"] == 40

    @pytest.mark.parametrize(
        "body",
        [
            {"action": "shove"},
            {"action": "raise_to", "amount": 0},
            {"action": "raise_to", "amount": -50},
            {"action": "call", "turn_id": 0},
        ],
        ids=["unknown-action", "zero", "negative", "turn-id-zero"],
    )
    def test_malformed_actions_are_rejected(self, client, match_id, body):
        response = client.post(
            f"/v1/matches/{match_id}/actions/self",
            json=body,
            headers=auth("key-http-alice"),
        )
        assert response.status_code == 422

    def test_illegal_amount_is_a_client_error(self, client, match_id):
        response = client.post(
            f"/v1/matches/{match_id}/actions/self",
            json={"action": "raise_to", "amount": 5000},
            headers=auth("key-http-alice"),
        )
        assert response.status_code == 400

    def test_unknown_match_is_not_found(self, client):
        response = client.post(
            "/v1/matches/nope/actions/self",
            json={"action": "call"},
            headers=auth("key-http-alice"),
        )
        assert response.status_code == 404

    @pytest.mark.parametrize(
        "body",
        [
            {"player_ids": ["solo"]},
            {"player_ids": ["x", "x"]},
            {"player_ids": ["x", "y"], "small_blind": 20, "big_blind": 20},
        ],
        ids=["one-player", "duplicate", "equal-blinds"],
    )
    def test_bad_match_settings_are_rejected(self, client, body):
        response = client.post(
            "/v1/matches", json=body, headers=auth("key-http-admin")
        )
        assert response.status_code == 400

    def test_dashboard_page_is_served_at_the_root(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert "Poker Bot Competition" in response.text

    def test_dashboard_page_has_no_api_schema_entry(self, client):
        response = client.get("/openapi.json")
        paths = response.json()["paths"]
        assert "/" not in paths

    def test_connected_player_without_a_seat_is_in_the_lobby(self, client):
        deps.api_keys.update({"key-http-carol": "http-carol"})
        deps.connections._connections["http-carol"] = AsyncMock()
        try:
            response = client.get("/v1/lobby")
            assert response.json()["players"] == ["http-carol"]
        finally:
            deps.connections._connections.pop("http-carol", None)
            deps.api_keys.pop("key-http-carol", None)

    def test_seated_player_is_not_in_the_lobby(self, client, match_id):
        deps.connections._connections["http-alice"] = AsyncMock()
        try:
            response = client.get("/v1/lobby")
            assert "http-alice" not in response.json()["players"]
        finally:
            deps.connections._connections.pop("http-alice", None)

    def test_seated_player_returns_to_the_lobby_when_the_match_ends(
        self, client, match_id
    ):
        deps.connections._connections["http-alice"] = AsyncMock()
        try:
            lobby = client.get("/v1/lobby").json()["players"]
            assert "http-alice" not in lobby
            ended = client.post(
                f"/v1/matches/{match_id}/end",
                json={"reason": "test", "mode": "terminate_as_is"},
                headers=auth("key-http-admin"),
            )
            assert ended.status_code == 200
            assert "http-alice" in client.get("/v1/lobby").json()["players"]
        finally:
            deps.connections._connections.pop("http-alice", None)
