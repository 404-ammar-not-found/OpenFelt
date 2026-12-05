from __future__ import annotations

import os
from typing import Optional

from fastapi import HTTPException, status

from game import GameService
from game.tournament import Tournament
from server.key_store import KeyStore
from server.server_settings import (
    check_production_keys,
    load_admin_api_keys,
    load_api_keys,
)
from server.websocket_connection_manager import ConnectionManager


def extract_token(
    authorization: Optional[str], query_api_key: Optional[str]
) -> Optional[str]:
    """Returns the bearer token, else the query-string key.

    The query-string form exists because browser and most websocket
    clients cannot set an ``Authorization`` header on the handshake.
    """
    if authorization:
        parts = authorization.strip().split(" ", 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return parts[1].strip()
    if query_api_key:
        return query_api_key.strip()
    return None


def _resolve_identity(
    token: Optional[str], key_mapping: dict, error_message: str
) -> str:
    if token is None or token not in key_mapping:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=error_message,
        )
    return key_mapping[token]


# Process-wide singletons. Every router imports these same objects, which is
# what lets an HTTP admin call and a websocket bot see the same match state.
api_keys = load_api_keys()
admin_api_keys = load_admin_api_keys()
check_production_keys(api_keys, admin_keys=admin_api_keys)
# Unset POKER_DB_PATH keeps keys in memory only, so plain uvicorn and the
# tests start clean every time. Docker sets it to a file on a volume.
key_store = KeyStore(os.getenv("POKER_DB_PATH", ":memory:"))
api_keys.update(key_store.load_keys())
connections = ConnectionManager()
games = GameService()
games.set_event_handlers(
    broadcast_cb=connections.broadcast_to_players,
    direct_cb=connections.send_to_player,
    connected_check=connections.is_connected,
)
tournament = Tournament(games, send_cb=connections.send_to_player)
games.set_match_ended_handler(tournament.on_match_ended)


def require_player_id(
    authorization: Optional[str],
    query_api_key: Optional[str],
) -> str:
    token = extract_token(authorization, query_api_key)
    return _resolve_identity(token, api_keys, "Invalid API key")


def require_admin_id(
    authorization: Optional[str],
    query_api_key: Optional[str],
) -> str:
    token = extract_token(authorization, query_api_key)
    return _resolve_identity(token, admin_api_keys, "Invalid admin API key")
