"""The realtime gateway: what bots in a tournament actually talk to."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.api import shared_runtime_dependencies as deps
from server.api.fastapi_application import app

PLAYERS = {"key-ws-alice": "ws-alice", "key-ws-bob": "ws-bob"}
ADMIN = {"Authorization": "Bearer admin-dev-key"}


@pytest.fixture
def client():
    deps.api_keys.update(PLAYERS)
    try:
        # The context manager runs every socket on one event loop, as in
        # production; otherwise each socket gets its own loop and the
        # shared GameService deadlocks across them.
        with TestClient(app) as test_client:
            yield test_client
    finally:
        for key in PLAYERS:
            deps.api_keys.pop(key, None)


@pytest.fixture
def match_id(client):
    """An armed heads-up match that deals once both bots connect."""
    created = client.post(
        "/v1/matches",
        json={
            "player_ids": ["ws-alice", "ws-bob"],
            "turn_timeout_seconds": 120,
        },
        headers=ADMIN,
    )
    match_id = created.json()["match_id"]
    assert client.post(f"/v1/matches/{match_id}/start", headers=ADMIN).json()[
        "status"
    ] in {"waiting", "running"}
    yield match_id
    deps.games._matches.pop(match_id, None)


def receive_until(ws, event_type: str, limit: int = 20) -> dict:
    for _ in range(limit):
        message = ws.receive_json()
        if message["type"] == event_type:
            return message
    raise AssertionError(f"no {event_type!r} within {limit} messages")


def test_unknown_key_is_closed_with_4401(client):
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/v1/ws?api_key=not-a-key") as ws:
            ws.receive_json()
    assert closed.value.code == 4401


def test_your_turn_carries_only_the_actors_own_cards(client, match_id):
    with client.websocket_connect("/v1/ws?api_key=key-ws-alice") as alice:
        assert alice.receive_json() == {
            "type": "connected",
            "player_id": "ws-alice",
        }
        with client.websocket_connect("/v1/ws?api_key=key-ws-bob") as bob:
            receive_until(bob, "connected")
            # Heads-up the button (alice, seated first) acts first.
            turn = receive_until(alice, "your_turn")

    full = client.get(
        f"/v1/matches/{match_id}/full-state", headers=ADMIN
    ).json()["state"]
    cards = {p["id"]: p["hole_cards"] for p in full["players"]}
    assert turn["state"]["hole_cards"] == cards["ws-alice"]
    sent = str(turn)
    assert not any(code in sent for code in cards["ws-bob"])


def test_second_connection_closes_the_first_with_4409(client):
    with client.websocket_connect("/v1/ws?api_key=key-ws-alice") as old:
        receive_until(old, "connected")
        with client.websocket_connect("/v1/ws?api_key=key-ws-alice") as new:
            receive_until(new, "connected")
            with pytest.raises(WebSocketDisconnect) as closed:
                old.receive_json()
            assert closed.value.code == 4409
            # The newer copy keeps working.
            new.send_json({"type": "chat"})
            assert new.receive_json()["type"] == "error"


def test_bad_messages_get_an_error_and_keep_the_connection(client, match_id):
    with client.websocket_connect("/v1/ws?api_key=key-ws-alice") as alice:
        receive_until(alice, "connected")
        for bad in ([], "hello", {"type": "chat"}, {"type": "action"}):
            alice.send_json(bad)
            assert alice.receive_json()["type"] == "error", bad
        # Still connected: an illegal action is refused, not fatal.
        alice.send_json(
            {"type": "action", "match_id": match_id, "action": "check"}
        )
        assert alice.receive_json()["type"] == "error"


def test_action_over_the_socket_moves_the_turn_to_the_opponent(
    client, match_id
):
    with client.websocket_connect("/v1/ws?api_key=key-ws-alice") as alice:
        receive_until(alice, "connected")
        with client.websocket_connect("/v1/ws?api_key=key-ws-bob") as bob:
            turn = receive_until(alice, "your_turn")
            alice.send_json(
                {
                    "type": "action",
                    "match_id": match_id,
                    "action": "call",
                    "turn_id": turn["turn_id"],
                }
            )
            assert receive_until(bob, "your_turn")["turn_id"] > turn["turn_id"]
