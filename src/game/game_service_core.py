from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .action_engine import apply_action, next_eligible_player
from .game_domain_models import (
    BroadcastCallback,
    DirectCallback,
    InvalidActionError,
    MatchNotFoundError,
    MatchStateError,
)
from .match_runtime import MatchRuntime
from .player import Player
from .poker_game import PokerGame
from .runtime_flow import (
    advance_and_settle_if_ready,
    current_actor_index,
    prepare_turn_event,
    resolve_match_progression,
)
from .state_projection import build_admin_state, build_public_state
from .turn_timeout_manager import TurnTimeoutManager

LOGGER = logging.getLogger(__name__)

ConnectedCheckCallback = Callable[[str], bool]
# 23 players x 2 hole cards + 5 board cards = 51 of the 52-card deck.
MAX_PLAYERS_PER_TABLE = 23
MatchEndedCallback = Callable[[MatchRuntime], Awaitable[None]]
# Turn clock for a player with no websocket: a crashed bot no longer stalls
# its table for the full timeout on every turn until it is blinded out.
# ponytail: HTTP-polling bots also count as socketless and get this shorter
# clock; track each player's last poll if they ever need the full one.
DISCONNECTED_TURN_SECONDS = 5


class GameService:
    """Owns every match and serialises each one's mutations.

    Every mutation of a match runs under that match's ``runtime.lock``.
    The service has no knowledge of sockets or HTTP: events leave only
    through the callbacks registered with ``set_event_handlers`` and
    ``set_match_ended_handler``, which the server wires to its websockets.
    """

    def __init__(self) -> None:
        self._matches: Dict[str, MatchRuntime] = {}
        self._broadcast_cb: Optional[BroadcastCallback] = None
        self._direct_cb: Optional[DirectCallback] = None
        self._connected_check: Optional[ConnectedCheckCallback] = None
        self._match_ended_cb: Optional[MatchEndedCallback] = None
        self._timeout_manager = TurnTimeoutManager(
            get_match=self.get_match,
            submit_action=self.submit_action,
            logger=LOGGER,
        )

    def set_event_handlers(
        self,
        *,
        broadcast_cb: BroadcastCallback,
        direct_cb: DirectCallback,
        connected_check: Optional[ConnectedCheckCallback] = None,
        match_ended_cb: Optional[MatchEndedCallback] = None,
    ) -> None:
        self._broadcast_cb = broadcast_cb
        self._direct_cb = direct_cb
        self._connected_check = connected_check
        self._match_ended_cb = match_ended_cb

    def _arm_turn_timer(
        self, runtime: MatchRuntime, player_id: str, turn_id: int
    ) -> None:
        seconds = runtime.turn_timeout_seconds
        if self._connected_check is not None and not self._connected_check(
            player_id
        ):
            seconds = min(seconds, DISCONNECTED_TURN_SECONDS)
        self._timeout_manager.schedule(runtime, player_id, turn_id, seconds)

    def set_match_ended_handler(
        self, match_ended_cb: Optional[MatchEndedCallback]
    ) -> None:
        self._match_ended_cb = match_ended_cb

    def create_match(
        self,
        *,
        player_ids: List[str],
        starting_stack: int = 1000,
        small_blind: int = 10,
        big_blind: int = 20,
        turn_timeout_seconds: int = 15,
        event_log_limit: int = 2000,
        max_hands: Optional[int] = None,
        wait_for_players: bool = True,
        blind_increase_every_hands: Optional[int] = None,
    ) -> MatchRuntime:
        if len(player_ids) < 2:
            raise MatchStateError("At least 2 players are required")
        if len(player_ids) > MAX_PLAYERS_PER_TABLE:
            raise MatchStateError(
                f"At most {MAX_PLAYERS_PER_TABLE} players fit at one table"
            )
        if len(set(player_ids)) != len(player_ids):
            raise MatchStateError("Duplicate player ids are not allowed")
        if small_blind >= big_blind:
            raise MatchStateError("big_blind must be larger than small_blind")
        if max_hands is not None and max_hands < 1:
            raise MatchStateError("max_hands must be at least 1 when set")
        if (
            blind_increase_every_hands is not None
            and blind_increase_every_hands < 1
        ):
            raise MatchStateError(
                "blind_increase_every_hands must be at least 1 when set"
            )

        seats = [
            Player(curr_balance=starting_stack, player_id=player_id)
            for player_id in player_ids
        ]

        engine = PokerGame(
            players=seats,
            big_blind_amount=big_blind,
            small_blind_amount=small_blind,
        )

        match_id = uuid.uuid4().hex[:12]
        runtime = MatchRuntime(
            match_id=match_id,
            engine=engine,
            turn_timeout_seconds=turn_timeout_seconds,
            event_log_limit=event_log_limit,
            max_hands=max_hands,
            wait_for_players=wait_for_players,
            blind_increase_every_hands=blind_increase_every_hands,
        )

        self._matches[match_id] = runtime
        self._log_event(runtime, "match_created", {"player_ids": player_ids})
        return runtime

    def list_matches(self) -> List[Dict[str, Any]]:
        return [
            {
                "match_id": runtime.match_id,
                "status": runtime.status,
                "player_ids": [seat.player_id for seat in runtime.players],
                "created_at": runtime.created_at,
            }
            for runtime in self._matches.values()
        ]

    def active_seated_player_ids(self) -> set:
        """Every player holding a seat in a match that is not finished.

        The lobby uses this to keep seated players out of the waiting
        room: a bot keeps its websocket open while it plays.
        """
        seated = set()
        for runtime in self._matches.values():
            if runtime.status in {"waiting", "running", "paused"}:
                seated.update(seat.player_id for seat in runtime.players)
        return seated

    def get_match(self, match_id: str) -> MatchRuntime:
        runtime = self._matches.get(match_id)
        if runtime is None:
            raise MatchNotFoundError(match_id)
        return runtime

    def get_public_state(
        self, match_id: str, viewer_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """State as ``viewer_id`` may see it: only their own hole cards."""
        runtime = self.get_match(match_id)
        actor_index = current_actor_index(runtime)
        return build_public_state(
            runtime,
            viewer_id,
            actor_index,
        )

    def get_logs_page(
        self, match_id: str, *, offset: int = 0, limit: int = 100
    ) -> Dict[str, Any]:
        runtime = self.get_match(match_id)

        safe_offset = max(0, offset)
        safe_limit = min(max(1, limit), 1000)
        events = list(runtime.action_log)
        total = len(events)
        page = events[safe_offset : safe_offset + safe_limit]

        return {
            "events": page,
            "offset": safe_offset,
            "limit": safe_limit,
            "total": total,
            "has_more": safe_offset + safe_limit < total,
            "log_capacity": runtime.event_log_limit,
        }

    def get_full_state_for_admin(self, match_id: str) -> Dict[str, Any]:
        """Unredacted state including every hole card, for admins only."""
        runtime = self.get_match(match_id)
        actor_index = current_actor_index(runtime)
        return build_admin_state(runtime, actor_index)

    def get_admin_actions(self, match_id: str) -> List[Dict[str, Any]]:
        runtime = self.get_match(match_id)
        return list(runtime.admin_actions)

    def _all_players_connected(self, runtime: MatchRuntime) -> bool:
        """Checks whether every match member has a live connection.

        Without a connection layer wired in (unit tests, embedded use)
        readiness cannot be observed and every player counts as ready.
        """
        if self._connected_check is None:
            return True
        return all(
            self._connected_check(seat.player_id) for seat in runtime.players
        )

    def _start_first_hand_locked(
        self, runtime: MatchRuntime
    ) -> tuple[
        Optional[Dict[str, Any]],
        List[Dict[str, Any]],
        Optional[str],
        Optional[Dict[str, Any]],
    ]:
        """Deals the first hand; must be called under the runtime lock.

        Returns (match_ended_event, broadcast_events, turn_player_id,
        turn_event) like ``resolve_match_progression``.
        """
        runtime.status = "running"
        return resolve_match_progression(runtime, self._log_event)

    async def _announce_hand_opening(
        self,
        runtime: MatchRuntime,
        opening: tuple[
            Optional[Dict[str, Any]],
            List[Dict[str, Any]],
            Optional[str],
            Optional[Dict[str, Any]],
        ],
    ) -> None:
        """Broadcasts match/hand opening events and arms the turn timer."""
        match_ended_event, events, turn_player_id, turn_event = opening
        await self._broadcast_match_event(
            runtime,
            {"type": "match_started", "match_id": runtime.match_id},
        )
        for event in events:
            await self._broadcast_match_event(runtime, event)
        if match_ended_event is not None:
            await self._broadcast_match_event(runtime, match_ended_event)
            await self._notify_match_ended(runtime)
            return
        if turn_player_id and turn_event:
            await self._send_turn_event(turn_player_id, turn_event)
            self._arm_turn_timer(
                runtime, turn_player_id, turn_event["turn_id"]
            )

    async def start_match(
        self, match_id: str, *, force: bool = False
    ) -> Dict[str, Any]:
        """Starts (or arms) a waiting match.

        With the readiness gate enabled and ``force`` unset, the match
        stays ``waiting`` until every member has connected; the deal
        then happens automatically via ``on_player_connected``.
        """
        runtime = self.get_match(match_id)

        async with runtime.lock:
            if runtime.status != "waiting":
                raise MatchStateError("Match has already started")

            runtime.start_requested = True

            if (
                runtime.wait_for_players
                and not force
                and not self._all_players_connected(runtime)
            ):
                self._log_event(runtime, "match_armed", {})
                return {
                    "match_id": match_id,
                    "status": "waiting",
                    "armed": True,
                }

            opening = self._start_first_hand_locked(runtime)

        await self._announce_hand_opening(runtime, opening)
        return {"match_id": match_id, "status": "running", "armed": False}

    async def on_player_connected(self, player_id: str) -> None:
        """Auto-starts armed matches whose members are now all online."""
        for runtime in list(self._matches.values()):
            if runtime.status != "waiting" or not runtime.start_requested:
                continue
            if not runtime.wait_for_players:
                continue
            if all(seat.player_id != player_id for seat in runtime.players):
                continue

            async with runtime.lock:
                if (
                    runtime.status != "waiting"
                    or not runtime.start_requested
                    or not self._all_players_connected(runtime)
                ):
                    continue
                opening = self._start_first_hand_locked(runtime)

            await self._announce_hand_opening(runtime, opening)

    async def submit_action(
        self,
        *,
        match_id: str,
        player_id: str,
        action: str,
        amount: Optional[int],
        turn_id: Optional[int],
        from_timeout: bool = False,
    ) -> None:
        # The websocket forwards raw JSON, so check types here, where every
        # transport meets. bool is excluded because True == 1 in Python.
        for name, value in (("amount", amount), ("turn_id", turn_id)):
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool)
            ):
                raise InvalidActionError(f"{name} must be a whole number")
        runtime = self.get_match(match_id)

        timeout_event: Optional[Dict[str, Any]] = None
        action_event: Optional[Dict[str, Any]] = None
        showdown_event: Optional[Dict[str, Any]] = None
        match_ended_event: Optional[Dict[str, Any]] = None
        hand_broadcast_events: List[Dict[str, Any]] = []
        turn_player_id: Optional[str] = None
        turn_event: Optional[Dict[str, Any]] = None

        async with runtime.lock:
            if runtime.status != "running":
                raise MatchStateError("Match is not running")

            actor_index = runtime.player_index(player_id)
            current_index = current_actor_index(runtime)
            if current_index is None or current_index != actor_index:
                raise InvalidActionError("It is not your turn")

            if turn_id is not None and turn_id != runtime.turn_id:
                raise InvalidActionError(
                    f"Stale turn id: got {turn_id}, expected {runtime.turn_id}"
                )

            if from_timeout:
                runtime.turn_task = None
                timeout_event = {
                    "type": "timeout",
                    "match_id": runtime.match_id,
                    "player_id": player_id,
                }
                self._log_event(runtime, "timeout", {"player_id": player_id})

            normalised_action = "raise_to" if action == "raise" else action
            action_name, emitted_amount = apply_action(
                runtime,
                actor_index,
                normalised_action,
                amount,
            )
            # Only a legal action stops the clock: a rejected one leaves
            # the turn timer running so a bad bot cannot stall the table.
            if not from_timeout:
                self._timeout_manager.cancel(runtime)

            action_event = {
                "type": "action",
                "match_id": runtime.match_id,
                "player_id": player_id,
                "action": action_name,
            }
            if emitted_amount is not None:
                action_event["amount"] = emitted_amount

            self._log_event(
                runtime,
                "action",
                {
                    "player_id": player_id,
                    "action": action_name,
                    "amount": emitted_amount,
                    "street": runtime.engine.curr_street,
                    "pot": runtime.engine.pot,
                },
            )

            # Pass the turn on before any street change, so a new street
            # still opens left of the button rather than after this seat.
            next_index = next_eligible_player(runtime, actor_index + 1)
            if next_index is not None:
                runtime.engine.turn_index = next_index
            showdown_event = advance_and_settle_if_ready(
                runtime, self._log_event
            )
            if showdown_event is not None:
                (
                    match_ended_event,
                    hand_broadcast_events,
                    turn_player_id,
                    turn_event,
                ) = resolve_match_progression(runtime, self._log_event)
            elif runtime.status == "running":
                turn_player_id, turn_event = prepare_turn_event(
                    runtime, self._log_event
                )

        if timeout_event:
            await self._broadcast_match_event(runtime, timeout_event)
        if action_event:
            await self._broadcast_match_event(runtime, action_event)
        if showdown_event:
            self._timeout_manager.cancel(runtime)
            await self._broadcast_match_event(runtime, showdown_event)
            for event in hand_broadcast_events:
                await self._broadcast_match_event(runtime, event)
            if match_ended_event is not None:
                await self._broadcast_match_event(runtime, match_ended_event)
                await self._notify_match_ended(runtime)
                return
        if turn_player_id and turn_event:
            await self._send_turn_event(turn_player_id, turn_event)
            self._arm_turn_timer(
                runtime, turn_player_id, turn_event["turn_id"]
            )

    async def pause_match(
        self, match_id: str, admin_id: str, reason: Optional[str]
    ) -> Dict[str, Any]:
        runtime = self.get_match(match_id)

        async with runtime.lock:
            if runtime.status != "running":
                raise MatchStateError("Only running matches can be paused")

            self._timeout_manager.cancel(runtime)
            runtime.status = "paused"
            runtime.paused_at = time.time()
            runtime.paused_by = admin_id
            runtime.pause_reason = reason
            runtime.admin_actions.append(
                {
                    "timestamp": runtime.paused_at,
                    "admin_id": admin_id,
                    "action": "pause",
                    "reason": reason,
                }
            )
            self._log_event(
                runtime,
                "admin_pause",
                {"admin_id": admin_id, "reason": reason},
            )

        event = {
            "type": "match_paused",
            "match_id": match_id,
            "admin_id": admin_id,
            "reason": reason,
        }
        await self._broadcast_match_event(runtime, event)
        return event

    async def resume_match(
        self, match_id: str, admin_id: str, reason: Optional[str]
    ) -> Dict[str, Any]:
        """Resumes a paused match and restarts the current turn's timer."""
        runtime = self.get_match(match_id)
        turn_player_id: Optional[str] = None
        turn_event: Optional[Dict[str, Any]] = None

        async with runtime.lock:
            if runtime.status != "paused":
                raise MatchStateError("Only paused matches can be resumed")

            runtime.status = "running"
            runtime.resumed_at = time.time()
            runtime.admin_actions.append(
                {
                    "timestamp": runtime.resumed_at,
                    "admin_id": admin_id,
                    "action": "resume",
                    "reason": reason,
                }
            )
            self._log_event(
                runtime,
                "admin_resume",
                {"admin_id": admin_id, "reason": reason},
            )

            turn_player_id, turn_event = prepare_turn_event(
                runtime, self._log_event
            )

        event = {
            "type": "match_resumed",
            "match_id": match_id,
            "admin_id": admin_id,
            "reason": reason,
        }
        await self._broadcast_match_event(runtime, event)

        if turn_player_id and turn_event:
            await self._send_turn_event(turn_player_id, turn_event)
            self._arm_turn_timer(
                runtime, turn_player_id, turn_event["turn_id"]
            )

        return event

    async def end_match(
        self,
        match_id: str,
        admin_id: str,
        reason: Optional[str],
        mode: str,
    ) -> Dict[str, Any]:
        runtime = self.get_match(match_id)

        async with runtime.lock:
            if runtime.status not in {"running", "paused", "waiting"}:
                raise MatchStateError("Only active matches can be ended")

            self._timeout_manager.cancel(runtime)
            if mode == "refund_committed":
                # The whole hand, not just this street: earlier streets'
                # chips are in the pot too and would otherwise vanish.
                for seat in runtime.players:
                    seat.curr_balance += seat.hand_contribution
                    seat.hand_contribution = 0
                    seat.curr_bet_amount = 0
                runtime.engine.pot = 0

            runtime.status = "finished"
            runtime.engine.curr_street = "admin_ended"
            runtime.end_reason = reason
            now = time.time()
            runtime.admin_actions.append(
                {
                    "timestamp": now,
                    "admin_id": admin_id,
                    "action": "end",
                    "reason": reason,
                    "mode": mode,
                }
            )
            self._log_event(
                runtime,
                "admin_end",
                {"admin_id": admin_id, "reason": reason, "mode": mode},
            )

        results = [
            {
                "player_id": seat.player_id,
                "stack": seat.curr_balance,
                "committed": seat.curr_bet_amount,
            }
            for seat in runtime.players
        ]

        event = {
            "type": "match_ended",
            "match_id": match_id,
            "admin_id": admin_id,
            "reason": reason,
            "mode": mode,
            "results": results,
        }
        await self._broadcast_match_event(runtime, event)
        await self._notify_match_ended(runtime)
        return event

    async def _notify_match_ended(self, runtime: MatchRuntime) -> None:
        """Fires the match-ended callback, never letting it break play."""
        if self._match_ended_cb is None:
            return
        try:
            await self._match_ended_cb(runtime)
        except Exception:
            LOGGER.exception(
                "match_ended callback failed for match_id=%s", runtime.match_id
            )

    async def _broadcast_match_event(
        self, runtime: MatchRuntime, event: Dict[str, Any]
    ) -> None:
        if self._broadcast_cb is None:
            return
        await self._broadcast_cb(
            [seat.player_id for seat in runtime.players],
            event,
        )

    async def _send_turn_event(
        self, player_id: str, event: Dict[str, Any]
    ) -> None:
        if self._direct_cb is None:
            return
        await self._direct_cb(player_id, event)

    def _log_event(
        self,
        runtime: MatchRuntime,
        event_type: str,
        payload: Dict[str, Any],
    ) -> None:
        runtime.action_log.append(
            {
                "timestamp": time.time(),
                "type": event_type,
                **payload,
            }
        )
