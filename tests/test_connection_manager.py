"""Websocket bookkeeping across reconnects."""

from __future__ import annotations

import asyncio

from server.websocket_connection_manager import ConnectionManager


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list = []

    async def accept(self) -> None:
        pass

    async def send_json(self, payload: dict) -> None:
        self.sent.append(payload)


# Through a tunnel the server often learns that a bot's old socket died
# only after the bot has already reconnected on a new one.
def test_stale_disconnect_keeps_the_newer_socket():
    async def scenario():
        manager = ConnectionManager()
        old, new = FakeSocket(), FakeSocket()
        await manager.connect("bot", old)
        await manager.connect("bot", new)
        await manager.disconnect("bot", old)
        await manager.send_to_player("bot", {"type": "ping"})
        return manager, new

    manager, new = asyncio.run(scenario())
    assert manager.is_connected("bot")
    assert new.sent == [{"type": "ping"}]


def test_disconnect_of_current_socket_removes_player():
    async def scenario():
        manager = ConnectionManager()
        socket = FakeSocket()
        await manager.connect("bot", socket)
        await manager.disconnect("bot", socket)
        return manager

    assert not asyncio.run(scenario()).is_connected("bot")
