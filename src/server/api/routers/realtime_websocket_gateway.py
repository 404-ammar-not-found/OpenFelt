from __future__ import annotations

import logging
from typing import Optional

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)

from game import InvalidActionError, MatchNotFoundError, MatchStateError
from server.api.shared_runtime_dependencies import (
    connections,
    games,
    require_player_id,
    tournament,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])


@router.websocket("/v1/ws")
async def websocket_gateway(
    websocket: WebSocket, api_key: Optional[str] = Query(default=None)
) -> None:
    """Authenticates a bot, then relays its actions until it disconnects.

    A JSON message of the wrong shape, or an illegal action, gets an
    ``error`` reply and the loop continues. A frame that is not JSON at all
    ends the connection, and the SDK then reconnects.
    """
    try:
        player_id = require_player_id(
            websocket.headers.get("authorization"), api_key
        )
    except HTTPException:
        await websocket.close(code=4401, reason="Invalid API key")
        return

    await connections.connect(player_id, websocket)
    await connections.send_to_player(
        player_id, {"type": "connected", "player_id": player_id}
    )
    resync = tournament.resync_event(player_id)
    if resync is not None:
        await connections.send_to_player(player_id, resync)
    try:
        await games.on_player_connected(player_id)
    except Exception:
        logger.exception(
            "Failed readiness check after connect for player_id=%s",
            player_id,
        )

    try:
        while True:
            payload = await websocket.receive_json()
            if not isinstance(payload, dict) or payload.get("type") != (
                "action"
            ):
                await connections.send_to_player(
                    player_id,
                    {
                        "type": "error",
                        "error": (
                            "Unsupported message type. Expected 'action'."
                        ),
                    },
                )
                continue

            match_id = payload.get("match_id")
            action = payload.get("action")
            amount = payload.get("amount")
            turn_id = payload.get("turn_id")
            if not match_id or not action:
                await connections.send_to_player(
                    player_id,
                    {
                        "type": "error",
                        "error": "action payload requires match_id and action",
                    },
                )
                continue

            try:
                await games.submit_action(
                    match_id=match_id,
                    player_id=player_id,
                    action=str(action),
                    amount=amount,
                    turn_id=turn_id,
                )
            except (
                MatchNotFoundError,
                MatchStateError,
                InvalidActionError,
            ) as exc:
                await connections.send_to_player(
                    player_id, {"type": "error", "error": str(exc)}
                )
    except WebSocketDisconnect:
        pass
    finally:
        await connections.disconnect(player_id, websocket)
