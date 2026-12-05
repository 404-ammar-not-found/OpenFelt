"""Betting rules enforced through GameService.submit_action.

Seats are button first: three-handed, a = button, b = small blind,
c = big blind; blinds 10/20, stacks 1000.
"""

from __future__ import annotations

import asyncio

import pytest
from match_driver import act, actor, new_match, stacks

from game.action_engine import legal_actions, min_raise_to
from game.game_domain_models import InvalidActionError
from game.game_service_core import GameService


def play(steps, players=("a", "b", "c"), **settings):
    """Runs ``(action, amount)`` steps from the first preflop decision."""

    async def scenario():
        service = GameService()
        runtime = new_match(service, players=players, **settings)
        await service.start_match(runtime.match_id)
        for action, amount in steps:
            await act(service, runtime, action, amount)
        return service, runtime

    return asyncio.run(scenario())


def rejected(steps, bad_action, amount=None, **settings):
    """Plays ``steps`` then asserts the next action is refused untouched."""

    async def scenario():
        service = GameService()
        runtime = new_match(service, **settings)
        await service.start_match(runtime.match_id)
        for action, step_amount in steps:
            await act(service, runtime, action, step_amount)
        before = (stacks(runtime), runtime.engine.pot, actor(runtime))
        with pytest.raises(InvalidActionError) as err:
            await act(service, runtime, bad_action, amount)
        after = (stacks(runtime), runtime.engine.pot, actor(runtime))
        assert after == before
        return str(err.value)

    return asyncio.run(scenario())


def legal(runtime):
    index = runtime.player_index(actor(runtime))
    return legal_actions(runtime, index), min_raise_to(runtime, index)


class TestTurnOrder:
    def test_preflop_starts_left_of_big_blind(self):
        _, runtime = play([])
        assert actor(runtime) == "a"

    def test_big_blind_gets_option_after_limps(self):
        _, runtime = play([("call", None), ("call", None)])

        assert runtime.engine.curr_street == "preflop"
        assert actor(runtime) == "c"
        assert legal(runtime) == (["fold", "check", "raise_to"], 40)

    def test_postflop_starts_left_of_button(self):
        _, runtime = play([("call", None), ("call", None), ("check", None)])

        assert runtime.engine.curr_street == "flop"
        assert actor(runtime) == "b"
        assert legal(runtime) == (["fold", "check", "bet"], 20)

    def test_heads_up_big_blind_acts_first_postflop(self):
        _, runtime = play([("call", None), ("check", None)], players="ab")

        assert runtime.engine.curr_street == "flop"
        assert actor(runtime) == "b"

    def test_raise_reopens_action_for_earlier_players(self):
        # Flop: b bets, c raises; b must answer before the turn card.
        _, runtime = play(
            [
                ("call", None),
                ("call", None),
                ("check", None),
                ("bet", 50),
                ("raise_to", 150),
                ("fold", None),
            ]
        )

        assert runtime.engine.curr_street == "flop"
        assert actor(runtime) == "b"
        assert legal(runtime)[0] == ["fold", "call", "raise_to"]

    def test_calls_close_the_street_after_a_bet(self):
        # The bettor is not asked again once everyone has called.
        preflop = [("call", None), ("call", None), ("check", None)]
        _, runtime = play(
            preflop + [("bet", 50), ("call", None)] + [("call", None)]
        )

        assert runtime.engine.curr_street == "turn"
        assert runtime.engine.pot == 60 + 150

    def test_checks_around_deal_the_next_street(self):
        preflop = [("call", None), ("call", None), ("check", None)]
        _, runtime = play(preflop + [("check", None)] * 3)

        assert runtime.engine.curr_street == "turn"
        assert len(runtime.engine.board.get_revealed_cards()) == 4


class TestRaiseSizes:
    def test_min_raise_grows_by_the_last_raise(self):
        # a raises 20 -> 60 (by 40), so b must reach 60 + 40 = 100.
        assert "at least 100" in rejected([("raise_to", 60)], "raise_to", 99)
        _, runtime = play([("raise_to", 60), ("raise_to", 100)])
        assert runtime.engine.call_amount == 100

    def test_raise_is_at_least_a_big_blind(self):
        # Opening preflop raise: 20 + 20.
        assert "at least 40" in rejected([], "raise_to", 39)

    def test_raise_above_stack_is_rejected(self):
        assert "exceed 1000" in rejected([], "raise_to", 1001)

    def test_raise_to_whole_stack_is_all_in(self):
        _, runtime = play([("raise_to", 1000)])
        seat = runtime.players[0]
        assert (seat.curr_balance, seat.is_all_in) == (0, True)

    def test_short_all_in_does_not_change_the_raise_size(self):
        # c has 120 left on the flop. b bets 100; c's all-in to 120 is
        # short of a full raise (200), so a's minimum stays 120 + 100,
        # not 120 + 20.
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            runtime.players[2].curr_balance = 140
            await service.start_match(runtime.match_id)
            for step in [("call",), ("call",), ("check",), ("bet", 100)]:
                await act(service, runtime, *step)
            await act(service, runtime, "raise_to", 120)
            return runtime

        runtime = asyncio.run(scenario())

        assert runtime.players[2].is_all_in
        assert actor(runtime) == "a"
        assert legal(runtime) == (["fold", "call", "raise_to"], 220)

    def test_postflop_bet_below_big_blind_is_rejected(self):
        preflop = [("call", None), ("call", None), ("check", None)]
        assert "at least 20" in rejected(preflop, "bet", 19)


class TestIllegalMoves:
    # The websocket passes amounts through without validation, so the
    # engine is the last line: a string crashed it and a fraction made
    # every stack after it a float.
    @pytest.mark.parametrize("amount", ["60", 60.5, True, [60]])
    def test_non_integer_amount_is_refused(self, amount):
        assert "whole number" in rejected([], "raise_to", amount)

    @pytest.mark.parametrize("turn_id", ["1", 1.0, True])
    def test_non_integer_turn_id_is_refused(self, turn_id):
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            with pytest.raises(InvalidActionError, match="whole number"):
                await service.submit_action(
                    match_id=runtime.match_id,
                    player_id=actor(runtime),
                    action="fold",
                    amount=None,
                    turn_id=turn_id,
                )
            return runtime

        runtime = asyncio.run(scenario())
        assert not any(seat.is_folded for seat in runtime.players)

    def test_cannot_check_facing_a_bet(self):
        assert "Illegal action 'check'" in rejected([], "check")

    def test_cannot_call_when_nothing_is_owed(self):
        steps = [("call", None), ("call", None)]
        assert "Illegal action 'call'" in rejected(steps, "call")

    def test_bet_needs_an_amount(self):
        preflop = [("call", None), ("call", None), ("check", None)]
        assert "requires an amount" in rejected(preflop, "bet", None)

    def test_out_of_turn_action_is_refused(self):
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            with pytest.raises(InvalidActionError, match="not your turn"):
                await service.submit_action(
                    match_id=runtime.match_id,
                    player_id="b",
                    action="fold",
                    amount=None,
                    turn_id=runtime.turn_id,
                )
            return runtime

        runtime = asyncio.run(scenario())
        assert not runtime.players[1].is_folded

    def test_unknown_player_is_refused(self):
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            with pytest.raises(InvalidActionError, match="Unknown player"):
                await service.submit_action(
                    match_id=runtime.match_id,
                    player_id="mallory",
                    action="fold",
                    amount=None,
                    turn_id=runtime.turn_id,
                )

        asyncio.run(scenario())

    def test_stale_turn_id_is_refused(self):
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            with pytest.raises(InvalidActionError, match="Stale"):
                await service.submit_action(
                    match_id=runtime.match_id,
                    player_id="a",
                    action="fold",
                    amount=None,
                    turn_id=runtime.turn_id - 1,
                )
            return runtime

        runtime = asyncio.run(scenario())
        assert not runtime.players[0].is_folded

    def test_raise_alias_is_accepted(self):
        _, runtime = play([("raise", 60)])
        assert runtime.engine.call_amount == 60
