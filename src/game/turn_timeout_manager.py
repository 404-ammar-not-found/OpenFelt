from __future__ import annotations

import asyncio
from logging import Logger
from typing import Awaitable, Callable

from .action_engine import legal_actions
from .match_runtime import MatchRuntime

GetMatchCallback = Callable[[str], MatchRuntime]
SubmitActionCallback = Callable[..., Awaitable[None]]


class TurnTimeoutManager:
    """Acts for a player whose turn clock runs out: check if legal, else fold.

    The fallback is submitted with the turn's ``turn_id``. If the player
    answered in the meantime, the turn has moved on and the engine rejects
    the fallback as stale, so a turn is never acted on twice.
    """

    def __init__(
        self,
        *,
        get_match: GetMatchCallback,
        submit_action: SubmitActionCallback,
        logger: Logger,
    ) -> None:
        self._get_match = get_match
        self._submit_action = submit_action
        self._logger = logger

    def schedule(
        self,
        runtime: MatchRuntime,
        player_id: str,
        turn_id: int,
        timeout_seconds: float,
    ) -> None:
        self.cancel(runtime)
        runtime.turn_task = asyncio.create_task(
            self._timeout_task(
                runtime.match_id,
                player_id,
                turn_id,
                timeout_seconds,
            )
        )

    def cancel(self, runtime: MatchRuntime) -> None:
        task = runtime.turn_task
        if task is not None and not task.done():
            task.cancel()
        runtime.turn_task = None

    async def _timeout_task(
        self,
        match_id: str,
        player_id: str,
        turn_id: int,
        timeout_seconds: float,
    ) -> None:
        try:
            await asyncio.sleep(timeout_seconds)
            runtime = self._get_match(match_id)
            actor_index = runtime.player_index(player_id)
            actions = legal_actions(runtime, actor_index)
            fallback_action = "check" if "check" in actions else "fold"
            await self._submit_action(
                match_id=match_id,
                player_id=player_id,
                action=fallback_action,
                amount=None,
                turn_id=turn_id,
                from_timeout=True,
            )
        except asyncio.CancelledError:
            return
        except Exception:
            self._logger.exception(
                "Timeout task failed for match_id=%s player_id=%s turn_id=%s",
                match_id,
                player_id,
                turn_id,
            )
