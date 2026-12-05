"""Tournament bracket, blind escalation, and all-in-on-blinds tests."""

from __future__ import annotations

import asyncio
import random
from collections import Counter
from typing import Any, Dict, List, Tuple

import pytest

from game.game_domain_models import MatchStateError
from game.game_service_core import GameService
from game.tournament import (
    SEATS_PER_TABLE,
    Tournament,
    split_into_tables,
    table_winner,
)

Sent = List[Tuple[str, Dict[str, Any]]]


def make_tournament() -> Tuple[GameService, Tournament, Sent]:
    service = GameService()
    sent: Sent = []

    async def send(player_id: str, event: Dict[str, Any]) -> None:
        sent.append((player_id, event))

    tournament = Tournament(service, send_cb=send)
    service.set_match_ended_handler(tournament.on_match_ended)
    return service, tournament, sent


async def drive_until_finished(
    service: GameService, tournament: Tournament, budget: int = 50_000
) -> None:
    """Check/calls every live turn across all tables until a champion."""
    for _ in range(budget):
        if tournament.status == "finished":
            return
        for table in list(tournament.tables):
            state = service.get_public_state(table["match_id"])
            player_id = state.get("current_player_id")
            if state.get("status") != "running" or player_id is None:
                continue
            viewer = service.get_public_state(
                table["match_id"], viewer_id=player_id
            )
            legal = viewer.get("legal_actions", [])
            await service.submit_action(
                match_id=table["match_id"],
                player_id=player_id,
                action="check" if "check" in legal else "call",
                amount=None,
                turn_id=state.get("turn_id"),
            )
    raise AssertionError("Tournament did not finish within the budget")


SETTINGS = dict(
    starting_stack=100,
    small_blind=5,
    big_blind=10,
    turn_timeout_seconds=3600,
    blind_increase_every_hands=2,
    max_hands=200,
)


class TestSplitting:
    @pytest.mark.parametrize(
        "count, expected_sizes",
        [
            (100, [9] * 4 + [8] * 8),
            (23, [8, 8, 7]),
            (20, [7, 7, 6]),
            (10, [5, 5]),
            (9, [9]),
            (5, [5]),
            (2, [2]),
            (250, [9] * 26 + [8] * 2),
        ],
    )
    def test_tables_are_as_even_as_possible(self, count, expected_sizes):
        players = [f"p{i}" for i in range(count)]
        tables = split_into_tables(players)

        assert [len(t) for t in tables] == expected_sizes
        assert sorted(p for t in tables for p in t) == sorted(players)

    def test_tables_never_exceed_seat_target(self):
        for count in range(2, 501):
            tables = split_into_tables([f"p{i}" for i in range(count)])
            sizes = [len(t) for t in tables]
            assert max(sizes) <= SEATS_PER_TABLE
            assert max(sizes) - min(sizes) <= 1
            assert min(sizes) >= 2

    def test_failed_start_leaves_tournament_restartable(self):
        async def scenario():
            _, tournament, _ = make_tournament()
            with pytest.raises(MatchStateError):
                await tournament.start(["solo"], **SETTINGS)
            assert tournament.status == "idle"
            await tournament.start(["a", "b"], **SETTINGS)
            assert tournament.status == "running"

        asyncio.run(scenario())

    def test_needs_two_players(self):
        with pytest.raises(MatchStateError):
            split_into_tables(["solo"])


class TestBlindEscalation:
    def test_blinds_double_every_n_hands(self):
        async def scenario():
            service = GameService()
            runtime = service.create_match(
                player_ids=["a", "b"],
                starting_stack=10_000,
                small_blind=5,
                big_blind=10,
                turn_timeout_seconds=3600,
                blind_increase_every_hands=3,
                max_hands=7,
                wait_for_players=False,
            )
            await service.start_match(runtime.match_id, force=True)
            levels = {}
            while runtime.status != "finished":
                levels[runtime.engine.hand_number] = (
                    runtime.engine.big_blind_amount
                )
                state = service.get_public_state(runtime.match_id)
                player_id = state["current_player_id"]
                viewer = service.get_public_state(
                    runtime.match_id, viewer_id=player_id
                )
                await service.submit_action(
                    match_id=runtime.match_id,
                    player_id=player_id,
                    action="fold"
                    if "fold" in viewer["legal_actions"]
                    else "check",
                    amount=None,
                    turn_id=state["turn_id"],
                )
            return levels

        levels = asyncio.run(scenario())
        assert levels == {1: 10, 2: 10, 3: 10, 4: 20, 5: 20, 6: 20, 7: 40}


class TestAllInOnBlinds:
    def test_hand_with_no_one_to_act_settles_instead_of_stalling(self):
        random.seed(7)

        async def scenario():
            service = GameService()
            runtime = service.create_match(
                player_ids=["a", "b"],
                starting_stack=5,
                small_blind=10,
                big_blind=20,
                turn_timeout_seconds=3600,
                wait_for_players=False,
            )
            await service.start_match(runtime.match_id, force=True)
            return runtime

        runtime = asyncio.run(scenario())
        stacks = sorted(seat.curr_balance for seat in runtime.players)
        assert stacks in ([0, 10], [5, 5])
        if stacks == [0, 10]:
            assert runtime.status == "finished"
            assert len(runtime.winner_ids) == 1

    def test_short_stack_all_in_on_blind_keeps_cards(self):
        async def scenario():
            service = GameService()
            runtime = service.create_match(
                player_ids=["a", "b", "c"],
                starting_stack=100,
                small_blind=10,
                big_blind=20,
                turn_timeout_seconds=3600,
                wait_for_players=False,
            )
            runtime.players[2].curr_balance = 15  # big blind seat, short
            await service.start_match(runtime.match_id, force=True)
            return runtime

        runtime = asyncio.run(scenario())
        short = runtime.players[2]
        assert short.is_all_in
        assert not short.is_folded
        assert not short.is_eliminated
        assert len(short.cards) == 2


class TestTournament:
    def test_two_rounds_produce_one_champion(self):
        random.seed(2024)
        players = [f"bot{i}" for i in range(23)]

        async def scenario():
            service, tournament, sent = make_tournament()
            await tournament.start(players, **SETTINGS)
            round_one = [dict(t) for t in tournament.tables]
            assert tournament.round == 1
            await drive_until_finished(service, tournament)
            return tournament, round_one, sent

        tournament, round_one, sent = asyncio.run(scenario())

        assert len(round_one) == 3
        sizes = Counter(len(t["player_ids"]) for t in round_one)
        assert sizes == {8: 2, 7: 1}

        completed = tournament.history[0]
        winners = [t["winner"] for t in completed]
        assert all(w in t["player_ids"] for w, t in zip(winners, completed))
        final = tournament.tables[0]
        assert tournament.round == 2
        assert sorted(final["player_ids"]) == sorted(winners)
        assert tournament.champion == final["winner"]
        assert tournament.champion in winners
        assert tournament.status == "finished"

        by_player: Dict[str, List[str]] = {}
        for player_id, event in sent:
            by_player.setdefault(player_id, []).append(event["type"])
        for player_id in players:
            types = by_player[player_id]
            assert types[0] == "table_assigned"
            assert types[-1] == "tournament_ended"
            should_be_out = player_id != tournament.champion
            assert ("eliminated" in types) == should_be_out
        # Table winners get a second seat assignment for the final.
        assert by_player[tournament.champion].count("table_assigned") == 2

    def test_small_field_goes_straight_to_final(self):
        random.seed(3)

        async def scenario():
            service, tournament, _ = make_tournament()
            await tournament.start(["a", "b", "c"], **SETTINGS)
            assert tournament.round == 1
            await drive_until_finished(service, tournament)
            return tournament

        tournament = asyncio.run(scenario())
        assert tournament.champion in {"a", "b", "c"}
        assert tournament.history == []

    def test_large_field_runs_until_one_table_remains(self):
        random.seed(7)
        players = [f"bot{i}" for i in range(100)]

        async def scenario():
            service, tournament, _ = make_tournament()
            await tournament.start(players, **SETTINGS)
            await drive_until_finished(service, tournament, budget=500_000)
            return tournament

        tournament = asyncio.run(scenario())
        assert tournament.status == "finished"
        assert tournament.round == 3
        rounds = tournament.history + [tournament.tables]
        assert [len(r) for r in rounds] == [12, 2, 1]
        for tables in rounds:
            assert all(len(t["player_ids"]) <= 9 for t in tables)
        for earlier, later in zip(rounds, rounds[1:]):
            winners = sorted(t["winner"] for t in earlier)
            seated = sorted(p for t in later for p in t["player_ids"])
            assert winners == seated
        assert tournament.champion == tournament.tables[0]["winner"]

    def test_admin_ending_a_table_still_advances(self):
        random.seed(5)

        async def scenario():
            service, tournament, _ = make_tournament()
            await tournament.start([f"p{i}" for i in range(4)], **SETTINGS)
            first = tournament.tables[0]["match_id"]
            await service.end_match(first, "admin", "test", "terminate_as_is")
            assert tournament.tables[0]["winner"] is not None
            await drive_until_finished(service, tournament)
            return tournament

        tournament = asyncio.run(scenario())
        assert tournament.status == "finished"
        assert tournament.champion is not None

    def test_admin_ended_table_counts_chips_bet_this_hand(self):
        # Ending "as is" leaves bets in the pot, so the stack alone would
        # hand the seat to whoever had bet least this hand.
        service = GameService()
        runtime = service.create_match(
            player_ids=["a", "b"],
            starting_stack=1000,
            small_blind=5,
            big_blind=10,
            wait_for_players=False,
        )
        a, b = runtime.players
        a.curr_balance, a.hand_contribution = 300, 600
        b.curr_balance, b.hand_contribution = 700, 0
        assert table_winner(runtime) == "a"

    def test_cannot_start_twice_while_running(self):
        async def scenario():
            _, tournament, _ = make_tournament()
            await tournament.start(["a", "b", "c", "d"], **SETTINGS)
            with pytest.raises(MatchStateError):
                await tournament.start(["a", "b"], **SETTINGS)

        asyncio.run(scenario())


class TestTablesCannotStall:
    async def _bb_option(self, timeout: float = 3600):
        service = GameService()
        runtime = service.create_match(
            player_ids=["a", "b"],
            starting_stack=100,
            small_blind=5,
            big_blind=10,
            turn_timeout_seconds=timeout,
            wait_for_players=False,
        )
        await service.start_match(runtime.match_id, force=True)
        # Heads-up: the button (a) limps, leaving b the big-blind option.
        await service.submit_action(
            match_id=runtime.match_id,
            player_id="a",
            action="call",
            amount=None,
            turn_id=None,
        )
        return service, runtime

    def test_bet_on_big_blind_option_is_treated_as_raise(self):
        async def scenario():
            service, runtime = await self._bb_option()
            await service.submit_action(
                match_id=runtime.match_id,
                player_id="b",
                action="bet",
                amount=30,
                turn_id=None,
            )
            return runtime

        runtime = asyncio.run(scenario())
        assert runtime.players[1].curr_bet_amount == 30
        assert runtime.engine.call_amount == 30

    def test_rejected_action_keeps_turn_timer_running(self):
        from game import InvalidActionError

        async def scenario():
            service, runtime = await self._bb_option(timeout=0.2)
            turn_before = runtime.turn_id
            with pytest.raises(InvalidActionError):
                await service.submit_action(
                    match_id=runtime.match_id,
                    player_id="b",
                    action="call",  # illegal: nothing to call
                    amount=None,
                    turn_id=None,
                )
            await asyncio.sleep(0.5)
            return runtime, turn_before

        runtime, turn_before = asyncio.run(scenario())
        # The timeout auto-checked b and play moved on.
        assert runtime.turn_id > turn_before
        assert any(e["type"] == "timeout" for e in runtime.action_log)


# Events sent while a bot is offline are dropped, so reconnecting must
# replay where the bot stands.
class TestResyncOnReconnect:
    def test_seated_player_gets_their_table_again(self):
        async def scenario():
            _, tournament, _ = make_tournament()
            await tournament.start(["a", "b", "c"], **SETTINGS)
            return tournament

        tournament = asyncio.run(scenario())
        event = tournament.resync_event("a")
        assert event["type"] == "table_assigned"
        assert event["match_id"] == tournament.tables[0]["match_id"]
        assert event["round"] == 1

    def test_knocked_out_player_learns_they_are_out(self):
        random.seed(5)

        async def scenario():
            service, tournament, _ = make_tournament()
            await tournament.start([f"p{i}" for i in range(12)], **SETTINGS)
            first = tournament.tables[0]
            await service.end_match(
                first["match_id"], "admin", "test", "terminate_as_is"
            )
            return tournament, first

        tournament, first = asyncio.run(scenario())
        loser = next(p for p in first["player_ids"] if p != first["winner"])
        event = tournament.resync_event(loser)
        assert event == {
            "type": "eliminated",
            "round": 1,
            "match_id": first["match_id"],
            "winner": first["winner"],
        }
        # The table winner is between rounds: nothing to replay yet.
        assert tournament.resync_event(first["winner"]) is None

    def test_nothing_to_replay_outside_a_running_tournament(self):
        _, tournament, _ = make_tournament()
        assert tournament.resync_event("a") is None

        async def scenario():
            await tournament.start(["a", "b"], **SETTINGS)

        asyncio.run(scenario())
        assert tournament.resync_event("stranger") is None


# The hand cap and blind growth are what guarantee every round ends.
class TestStartSettings:
    @pytest.mark.parametrize(
        "field", ["max_hands", "blind_increase_every_hands"]
    )
    def test_tournament_cannot_disable_its_stall_guards(self, field):
        from pydantic import ValidationError

        from server.api_request_models import TournamentStartRequest

        with pytest.raises(ValidationError):
            TournamentStartRequest(**{field: None})


class TestDisconnectedTurnClock:
    def test_socketless_player_gets_the_short_clock(self):
        from types import SimpleNamespace

        from game.game_service_core import DISCONNECTED_TURN_SECONDS

        service = GameService()
        seen: Dict[str, float] = {}
        service._timeout_manager.schedule = (
            lambda runtime, pid, turn_id, seconds: seen.__setitem__(
                pid, seconds
            )
        )
        service._connected_check = lambda pid: pid != "gone"
        runtime = SimpleNamespace(turn_timeout_seconds=15)

        service._arm_turn_timer(runtime, "live", 1)
        service._arm_turn_timer(runtime, "gone", 2)

        assert seen == {"live": 15, "gone": DISCONNECTED_TURN_SECONDS}
