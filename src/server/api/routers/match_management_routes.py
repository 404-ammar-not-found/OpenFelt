from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, status

from game import InvalidActionError, MatchNotFoundError, MatchStateError
from server.api.shared_runtime_dependencies import (
    games,
    require_admin_id,
    require_player_id,
)
from server.api_request_models import (
    CreateMatchRequest,
    EndMatchRequest,
    PauseMatchRequest,
    ResumeMatchRequest,
    SubmitActionRequest,
)

router = APIRouter(prefix="/v1", tags=["matches"])


@router.get("/matches")
async def list_matches() -> dict:
    """Lists all available matches."""
    return {"matches": games.list_matches()}


@router.post("/matches")
async def create_match(
    request: CreateMatchRequest,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Creates a new poker match."""
    require_admin_id(authorization, x_admin_key)

    try:
        match = games.create_match(
            player_ids=request.player_ids,
            starting_stack=request.starting_stack,
            small_blind=request.small_blind,
            big_blind=request.big_blind,
            turn_timeout_seconds=request.turn_timeout_seconds,
            event_log_limit=request.event_log_limit,
            max_hands=request.max_hands,
            wait_for_players=request.wait_for_players,
            blind_increase_every_hands=request.blind_increase_every_hands,
        )
    except MatchStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    return {
        "match_id": match.match_id,
        "status": match.status,
        "event_log_limit": match.event_log_limit,
        "state": games.get_public_state(match.match_id),
    }


@router.post("/matches/{match_id}/start")
async def start_match(
    match_id: str,
    force: bool = Query(default=False),
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Starts an existing match."""
    require_admin_id(authorization, x_admin_key)

    try:
        result = await games.start_match(match_id, force=force)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc
    except MatchStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    return result


@router.get("/matches/{match_id}")
async def get_match_state(
    match_id: str,
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict:
    """Public state of a match, plus the caller's own hole cards.

    Hole cards are shown only to the player whose API key made the request.
    Without a key the caller is a spectator and sees no hole cards. A key
    that is supplied but unknown is rejected with 401 rather than silently
    downgraded, so a misconfigured bot fails loudly.
    """
    # The viewer must come from the key and never from a parameter: any
    # client-chosen viewer would let a bot read its opponents' cards.
    viewer_id = None
    if authorization or x_api_key:
        viewer_id = require_player_id(authorization, x_api_key)
    try:
        state = games.get_public_state(match_id, viewer_id=viewer_id)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc

    return {"match_id": match_id, "state": state}


@router.get("/matches/{match_id}/events")
async def get_match_events(
    match_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=1000),
) -> dict:
    """Gets paged events for a match."""
    try:
        payload = games.get_logs_page(match_id, offset=offset, limit=limit)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc
    return {"match_id": match_id, **payload}


@router.post("/matches/{match_id}/pause")
async def pause_match(
    match_id: str,
    request: PauseMatchRequest,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Pauses a running match by admin command."""
    admin_id = require_admin_id(authorization, x_admin_key)

    try:
        return await games.pause_match(match_id, admin_id, request.reason)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc
    except MatchStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post("/matches/{match_id}/resume")
async def resume_match(
    match_id: str,
    request: ResumeMatchRequest,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Resumes a paused match by admin command."""
    admin_id = require_admin_id(authorization, x_admin_key)

    try:
        return await games.resume_match(match_id, admin_id, request.reason)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc
    except MatchStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.post("/matches/{match_id}/end")
async def end_match(
    match_id: str,
    request: EndMatchRequest,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Ends an active match by admin command."""
    admin_id = require_admin_id(authorization, x_admin_key)

    try:
        return await games.end_match(
            match_id,
            admin_id,
            request.reason,
            request.mode,
        )
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc
    except MatchStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc


@router.get("/matches/{match_id}/full-state")
async def get_match_full_state(
    match_id: str,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Gets the full private state for admin inspection."""
    require_admin_id(authorization, x_admin_key)

    try:
        state = games.get_full_state_for_admin(match_id)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc

    return {"match_id": match_id, "state": state}


@router.get("/matches/{match_id}/admin-actions")
async def get_match_admin_actions(
    match_id: str,
    authorization: Optional[str] = Header(default=None),
    x_admin_key: Optional[str] = Header(default=None),
) -> dict:
    """Gets the admin action history for a match."""
    require_admin_id(authorization, x_admin_key)

    try:
        actions = games.get_admin_actions(match_id)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc

    return {"match_id": match_id, "admin_actions": actions}


@router.post("/matches/{match_id}/actions/self")
async def submit_action_self(
    match_id: str,
    request: SubmitActionRequest,
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> dict:
    """Submits an action for the authenticated player."""
    player_id = require_player_id(authorization, x_api_key)

    try:
        await games.submit_action(
            match_id=match_id,
            player_id=player_id,
            action=request.action,
            amount=request.amount,
            turn_id=request.turn_id,
        )
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Match not found"
        ) from exc
    except (MatchStateError, InvalidActionError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc

    return {"ok": True}
