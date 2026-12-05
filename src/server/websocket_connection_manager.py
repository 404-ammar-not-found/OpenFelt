import asyncio
import logging
from typing import Dict, Iterable, List, Tuple

from fastapi import WebSocket

LOGGER = logging.getLogger(__name__)


class ConnectionManager:
    """Holds the one live websocket per player that events are sent to.

    A player who connects again replaces their previous socket, so the
    latest connection always receives events. The older socket is closed
    with code 4409, which tells a second copy of the same bot to stop
    instead of reconnecting and evicting the newer one in turn.
    """

    def __init__(self) -> None:
        self._connections: Dict[str, WebSocket] = {}
        self._lock = asyncio.Lock()

    async def connect(self, player_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            previous = self._connections.get(player_id)
            self._connections[player_id] = websocket
        if previous is not None and previous is not websocket:
            try:
                await previous.close(
                    code=4409, reason="Replaced by a newer connection"
                )
            except Exception:
                # Usually already dead: a bot reconnecting after a drop.
                pass

    async def disconnect(self, player_id: str, websocket: WebSocket) -> None:
        """Forgets ``websocket`` only if it is still the player's live socket.

        Through a tunnel the server often notices that a bot's old socket
        died after the bot has already reconnected. Removing by player id
        alone would then evict the new socket, and the bot would silently
        stop receiving events while still connected.
        """
        await self._disconnect_if_current(player_id, websocket)

    def is_connected(self, player_id: str) -> bool:
        return player_id in self._connections

    def connected_ids(self) -> List[str]:
        return list(self._connections.keys())

    async def send_to_player(self, player_id: str, payload: dict) -> None:
        """Sends ``payload`` if the player is connected, otherwise drops it.

        Nothing is queued for offline players. A failed send is treated as
        a dead socket and forgotten, so the caller is never interrupted by
        one bot's broken connection.
        """
        async with self._lock:
            websocket = self._connections.get(player_id)
        if websocket is None:
            return
        try:
            await websocket.send_json(payload)
        except Exception:
            LOGGER.debug("Dropping dead websocket for player_id=%s", player_id)
            await self._disconnect_if_current(player_id, websocket)

    async def broadcast_to_players(
        self, player_ids: Iterable[str], payload: dict
    ) -> None:
        """Sends to every connected player concurrently.

        Sends run outside the lock and in parallel so that one slow socket
        cannot delay the rest of the table. Failed sockets are forgotten in
        the same way as in ``send_to_player``.
        """
        targets: List[Tuple[str, WebSocket]] = []
        async with self._lock:
            for player_id in player_ids:
                websocket = self._connections.get(player_id)
                if websocket is not None:
                    targets.append((player_id, websocket))

        if not targets:
            return

        send_results = await asyncio.gather(
            *(websocket.send_json(payload) for _, websocket in targets),
            return_exceptions=True,
        )

        failed_targets = [
            (player_id, websocket)
            for (player_id, websocket), result in zip(targets, send_results)
            if isinstance(result, Exception)
        ]

        for player_id, websocket in failed_targets:
            LOGGER.debug(
                "Dropping dead websocket during broadcast for player_id=%s",
                player_id,
            )
            await self._disconnect_if_current(player_id, websocket)

    async def _disconnect_if_current(
        self, player_id: str, websocket: WebSocket
    ) -> None:
        async with self._lock:
            current = self._connections.get(player_id)
            if current is websocket:
                self._connections.pop(player_id, None)
