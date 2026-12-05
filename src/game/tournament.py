"""Multi-round knockout tournament built on top of GameService matches.

Each round splits the survivors across tables of at most
``SEATS_PER_TABLE``; each table plays until one player owns every chip
(or the hand cap hits, in which case the chip leader advances). Table
winners are reshuffled into the next round until a single table is
left; its winner is the champion.
"""

from __future__ import annotations

import asyncio
import math
import random
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .game_domain_models import MatchStateError
from .game_service_core import GameService
from .match_runtime import MatchRuntime

SEATS_PER_TABLE = 9  # full ring
SendCallback = Callable[[str, Dict[str, Any]], Awaitable[None]]


def split_into_tables(player_ids: List[str]) -> List[List[str]]:
    """Deals players round-robin onto ``ceil(n / SEATS_PER_TABLE)`` tables.

    Table sizes differ by at most one and never exceed
    ``SEATS_PER_TABLE``; with two or more players every table has >= 2.
    """
    if len(player_ids) < 2:
        raise MatchStateError("At least 2 players are required")
    table_count = math.ceil(len(player_ids) / SEATS_PER_TABLE)
    return [player_ids[i::table_count] for i in range(table_count)]


def table_winner(runtime: MatchRuntime) -> str:
    """Player advancing from a finished table.

    Natural ends already set ``winner_ids``; admin-ended tables fall
    back to the chip leader. Chips bet this hand still belong to their
    bettor, because ending "as is" leaves them in the pot.
    """
    # ponytail: a chip-count tie goes to the first listed seat. Use a coin
    # flip if that ever decides a real event.
    if runtime.winner_ids:
        return runtime.winner_ids[0]
    return max(
        runtime.players,
        key=lambda seat: seat.curr_balance + seat.hand_contribution,
    ).player_id


class Tournament:
    """Runs one multi-round knockout on top of ``GameService`` matches.

    The bracket advances from ``on_match_ended``, which the server registers
    as the game service's match-ended callback.
    """

    # ponytail: one tournament per server process, held in memory, so a
    # restart loses the bracket. Persist it if surviving restarts matters.

    def __init__(
        self, games: GameService, send_cb: Optional[SendCallback] = None
    ) -> None:
        self._games = games
        self._send = send_cb
        self._lock = asyncio.Lock()
        self._settings: Dict[str, Any] = {}
        self.status = "idle"
        self.round = 0
        self.entrants: List[str] = []
        self.tables: List[Dict[str, Any]] = []
        self.history: List[List[Dict[str, Any]]] = []
        self.champion: Optional[str] = None

    async def start(self, player_ids: List[str], **settings: Any) -> None:
        """Seats the entrants and deals round 1.

        With nine or fewer entrants round 1 is a single table and is
        therefore also the final.
        """
        async with self._lock:
            if self.status == "running":
                raise MatchStateError("A tournament is already running")
            entrants = list(dict.fromkeys(player_ids))
            groups = split_into_tables(random.sample(entrants, len(entrants)))
            self._settings = settings
            self.entrants = entrants
            self.history = []
            self.tables = []
            self.champion = None
            self.status = "running"
            try:
                launched = self._create_round(1, groups)
            except Exception:
                self.status = "idle"
                raise
        await self._start_tables(launched)

    async def on_match_ended(self, runtime: MatchRuntime) -> None:
        """Records a table result and advances the bracket when complete."""
        launched: List[MatchRuntime] = []
        notices: List[tuple[str, Dict[str, Any]]] = []
        async with self._lock:
            table = next(
                (t for t in self.tables if t["match_id"] == runtime.match_id),
                None,
            )
            if table is None or table["winner"] is not None:
                return
            winner = table_winner(runtime)
            table["winner"] = winner
            notices = [
                (
                    player_id,
                    {
                        "type": "eliminated",
                        "round": self.round,
                        "match_id": runtime.match_id,
                        "winner": winner,
                    },
                )
                for player_id in table["player_ids"]
                if player_id != winner
            ]

            if all(t["winner"] is not None for t in self.tables):
                winners = [t["winner"] for t in self.tables]
                if len(winners) > 1:
                    groups = split_into_tables(
                        random.sample(winners, len(winners))
                    )
                    launched = self._create_round(self.round + 1, groups)
                else:
                    self.champion = winners[0]
                    self.status = "finished"
                    event = {"type": "tournament_ended", **self.snapshot()}
                    notices += [(p, event) for p in self.entrants]

        for player_id, event in notices:
            await self._notify(player_id, event)
        await self._start_tables(launched)

    def resync_event(self, player_id: str) -> Optional[Dict[str, Any]]:
        """The event that tells a reconnecting bot where it stands.

        Events sent while a bot was offline are dropped, so a bot that
        missed ``table_assigned`` would idle forever and one that missed
        ``eliminated`` would never exit. Only replayed while running: a
        finished tournament's entrants may be waiting for the next one.
        """
        if self.status != "running":
            return None
        rounds = self.history + [self.tables]
        for number, tables in enumerate(rounds, start=1):
            for table in tables:
                if player_id not in table["player_ids"]:
                    continue
                if table["winner"] is None:
                    return {
                        "type": "table_assigned",
                        "round": number,
                        "match_id": table["match_id"],
                        "player_ids": list(table["player_ids"]),
                    }
                if table["winner"] != player_id:
                    return {
                        "type": "eliminated",
                        "round": number,
                        "match_id": table["match_id"],
                        "winner": table["winner"],
                    }
        return None

    def snapshot(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "round": self.round,
            "entrants": list(self.entrants),
            "tables": [dict(t) for t in self.tables],
            "completed_rounds": [
                [dict(t) for t in tables] for tables in self.history
            ],
            "champion": self.champion,
        }

    def _create_round(
        self, round_number: int, groups: List[List[str]]
    ) -> List[MatchRuntime]:
        """Creates (but does not start) one match per table group."""
        if self.tables:
            self.history.append(self.tables)
        self.round = round_number
        self.tables = []
        runtimes = []
        for group in groups:
            runtime = self._games.create_match(
                player_ids=group,
                starting_stack=self._settings.get("starting_stack", 1000),
                small_blind=self._settings.get("small_blind", 10),
                big_blind=self._settings.get("big_blind", 20),
                turn_timeout_seconds=self._settings.get(
                    "turn_timeout_seconds", 15
                ),
                max_hands=self._settings.get("max_hands"),
                blind_increase_every_hands=self._settings.get(
                    "blind_increase_every_hands"
                ),
            )
            self.tables.append(
                {
                    "match_id": runtime.match_id,
                    "player_ids": list(group),
                    "winner": None,
                }
            )
            runtimes.append(runtime)
        return runtimes

    async def _start_tables(self, runtimes: List[MatchRuntime]) -> None:
        """Tells each player their table, then deals.

        Runs outside the bracket lock because a table can finish during its
        own opening deal (every seat all-in from the blinds), which
        re-enters ``on_match_ended`` and would deadlock on the lock.

        Tables are force-started because entrants were taken from live
        connections. A bot that drops afterwards is auto-checked or
        auto-folded by the turn timer rather than holding its table at the
        readiness gate.
        """
        for runtime in runtimes:
            player_ids = [seat.player_id for seat in runtime.players]
            for player_id in player_ids:
                await self._notify(
                    player_id,
                    {
                        "type": "table_assigned",
                        "round": self.round,
                        "match_id": runtime.match_id,
                        "player_ids": player_ids,
                    },
                )
        for runtime in runtimes:
            await self._games.start_match(runtime.match_id, force=True)

    async def _notify(self, player_id: str, event: Dict[str, Any]) -> None:
        if self._send is not None:
            await self._send(player_id, event)
