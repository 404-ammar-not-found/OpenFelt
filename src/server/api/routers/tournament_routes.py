from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Header, HTTPException, status

from game import MatchStateError
from server.api.shared_runtime_dependencies import (
    api_keys,
    connections,
    games,
    key_store,
    require_admin_id,
    tournament,
)
from server.api_request_models import TournamentStartRequest

router = APIRouter(prefix="/v1", tags=["tournament"])


def _lobby() -> list[str]:
    """Bots with a live websocket, a valid key and no seat at a table.

    A playing bot keeps its websocket open, so connectedness alone
    would put seated bots back into the waiting room.
    """
    registered = set(api_keys.values())
    seated = games.active_seated_player_ids()
    return [
        pid
        for pid in connections.connected_ids()
        if pid in registered and pid not in seated
    ]


@router.get("/lobby")
async def get_lobby() -> dict:
    """Lists bots currently connected and eligible to be seated."""
    return {"players": _lobby()}


@router.get("/tournament")
async def get_tournament() -> dict:
    """Returns the current tournament bracket."""
    return tournament.snapshot()


@router.post("/tournament/start")
async def start_tournament(
    request: TournamentStartRequest,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Seats every connected bot and starts round 1."""
    require_admin_id(authorization, x_admin_key)
    if request.small_blind >= request.big_blind:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="big_blind must be larger than small_blind",
        )
    try:
        await tournament.start(_lobby(), **request.model_dump())
    except MatchStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    # Only bots in the lobby at the start get seats, so a later signup
    # could never play. Closing here tells latecomers so straight away.
    key_store.set_setting("registration_open", "false")
    return tournament.snapshot()
