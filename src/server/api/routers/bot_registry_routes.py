from __future__ import annotations

import os
import secrets
from typing import Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException

from server.api.shared_runtime_dependencies import (
    admin_api_keys,
    api_keys,
    key_store,
    require_admin_id,
    require_player_id,
)
from server.api_request_models import (
    CreatePlayerRequest,
    RegisterRequest,
    RegistrationSettingsRequest,
    RotatePlayerKeyRequest,
)

router = APIRouter(prefix="/v1", tags=["bots"])

# High enough for any realistic room, low enough to stop a script filling
# the lobby. REGISTRATION_LIMIT or the admin endpoint overrides it.
DEFAULT_REGISTRATION_LIMIT = 200


def _registration_status() -> Dict[str, object]:
    # Stored settings win over the environment so that an admin change, and
    # the automatic close at tournament start, survive a restart.
    env_limit = os.getenv("REGISTRATION_LIMIT", "").strip()
    default_limit = int(env_limit) if env_limit.isdigit() else None
    limit = key_store.get_setting("registration_limit")
    return {
        "open": key_store.get_setting("registration_open", "true") == "true",
        "limit": int(limit or default_limit or DEFAULT_REGISTRATION_LIMIT),
        "registered": key_store.count_registered(),
    }


def _add_key(api_key: str, player_id: str, source: str) -> None:
    api_keys[api_key] = player_id
    key_store.add_key(api_key, player_id, source)


def _refuse_taken_key(api_key: str, player_id: str) -> None:
    # Assigning a key that is already mapped would silently move it, so a
    # mistyped admin command could unseat a player mid-tournament.
    owner = api_keys.get(api_key)
    if api_key in admin_api_keys or (owner and owner != player_id):
        raise HTTPException(409, "That API key is already in use")


def _revoke_player(player_id: str) -> List[str]:
    revoked = [key for key, value in api_keys.items() if value == player_id]
    for key in revoked:
        del api_keys[key]
    key_store.remove_player(player_id)
    return revoked


@router.get("/bots")
async def list_bots() -> dict:
    """Lists all registered bot identifiers."""
    return {"bots": list(api_keys.values())}


@router.get("/me")
async def whoami(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict:
    """Resolves the calling player's identity from their API key."""
    player_id = require_player_id(authorization, x_api_key)
    return {"player_id": player_id}


@router.post("/register")
async def register(request: RegisterRequest) -> dict:
    """Self-service signup: claim a name and receive a key, no admin needed.

    Disabled unless ``REGISTRATION_CODE`` is set. The code is shared in the
    room so that strangers who find the public tunnel URL cannot join. Each
    name can be claimed once. Registration closes when the tournament
    starts and once the admin-set limit of names is reached.
    """
    expected = os.getenv("REGISTRATION_CODE", "")
    if not expected:
        raise HTTPException(403, "Self-registration is disabled")
    # The code is checked before any state, so a caller without it cannot
    # learn whether registration is open or how many players there are.
    if not secrets.compare_digest(request.code.encode(), expected.encode()):
        raise HTTPException(403, "Wrong registration code")
    status = _registration_status()
    if not status["open"]:
        raise HTTPException(403, "Registration is closed")
    if status["registered"] >= status["limit"]:
        raise HTTPException(
            403, f"Registration is full ({status['limit']} players)"
        )
    if request.player_id in api_keys.values():
        raise HTTPException(409, f"Name '{request.player_id}' is taken")
    api_key = secrets.token_hex(16)
    _add_key(api_key, request.player_id, "register")
    return {"player_id": request.player_id, "api_key": api_key}


@router.get("/admin/registration")
async def get_registration(
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Whether self-registration is open, its limit and how many joined."""
    require_admin_id(authorization, x_admin_key)
    return _registration_status()


@router.post("/admin/registration")
async def set_registration(
    request: RegistrationSettingsRequest,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Opens or closes self-registration and sets its limit.

    Starting the tournament closes it automatically; send
    ``{"open": true}`` to let latecomers in for a later tournament.
    """
    require_admin_id(authorization, x_admin_key)
    if request.open is not None:
        key_store.set_setting("registration_open", str(request.open).lower())
    if request.limit is not None:
        key_store.set_setting("registration_limit", str(request.limit))
    return _registration_status()


@router.post("/admin/players")
async def create_player(
    request: CreatePlayerRequest,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Creates a player and assigns an API key.

    Works even when self-registration is closed or full, so the admin can
    always let a specific person in.
    """
    require_admin_id(authorization, x_admin_key)

    if request.player_id in api_keys.values():
        return {"player_id": request.player_id, "created": False}

    api_key = request.api_key or secrets.token_urlsafe(24)
    _refuse_taken_key(api_key, request.player_id)
    _add_key(api_key, request.player_id, "admin")
    return {
        "player_id": request.player_id,
        "api_key": api_key,
        "created": True,
    }


@router.get("/admin/players")
async def list_players(
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Lists players and their assigned API keys."""
    require_admin_id(authorization, x_admin_key)

    players: Dict[str, List[str]] = {}
    for api_key, player_id in api_keys.items():
        players.setdefault(player_id, []).append(api_key)
    return {"players": players}


@router.delete("/admin/players/{player_id}")
async def delete_player(
    player_id: str,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Deletes a player and revokes all mapped API keys."""
    require_admin_id(authorization, x_admin_key)

    revoked_keys = _revoke_player(player_id)

    return {
        "player_id": player_id,
        "deleted": len(revoked_keys) > 0,
        "revoked_keys": revoked_keys,
    }


@router.post("/admin/players/{player_id}/rotate-key")
async def rotate_player_key(
    player_id: str,
    request: RotatePlayerKeyRequest,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Rotates the API key for a player."""
    require_admin_id(authorization, x_admin_key)

    # Keep the original source so a self-registered player who rotates
    # still counts toward the registration limit.
    source = key_store.source_of(player_id) or "admin"
    if request.api_key:
        _refuse_taken_key(request.api_key, player_id)
    old_keys = _revoke_player(player_id)

    new_key = request.api_key or secrets.token_urlsafe(24)
    _add_key(new_key, player_id, source)

    return {
        "player_id": player_id,
        "old_keys": old_keys,
        "new_key": new_key,
    }
