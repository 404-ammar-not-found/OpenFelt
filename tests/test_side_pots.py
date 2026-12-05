"""Side pots: a player can only win what they matched."""

from __future__ import annotations

import pytest

from game.game_service_core import GameService
from game.poker_card import PokerCard
from game.showdown_resolver import build_pots, settle_showdown


def card(code: str) -> PokerCard:
    ranks = {"A": 1, "T": 10, "J": 11, "Q": 12, "K": 13}
    suits = {"S": "spades", "H": "hearts", "D": "diamonds", "C": "clubs"}
    number = ranks.get(code[0]) or int(code[0])
    return PokerCard(card_number=number, card_suit=suits[code[1]])


class TestBuildPots:
    def test_short_all_in_only_contests_the_main_pot(self):
        pots = build_pots({"a": 100, "b": 500, "c": 500}, live={"a", "b", "c"})
        assert pots == [(300, ["a", "b", "c"]), (800, ["b", "c"])]

    def test_folded_chips_stay_in_the_pots_they_reached(self):
        pots = build_pots({"a": 100, "b": 300, "c": 300}, live={"a", "c"})
        assert pots == [(300, ["a", "c"]), (400, ["c"])]

    def test_uncalled_excess_returns_to_the_bettor(self):
        pots = build_pots({"a": 1000, "b": 200}, live={"a", "b"})
        assert pots == [(400, ["a", "b"]), (800, ["a"])]

    def test_equal_stacks_make_one_pot(self):
        pots = build_pots({"a": 200, "b": 200, "c": 50}, live={"a", "b"})
        assert pots == [(450, ["a", "b"])]


def showdown(contributions, hands, board, folded=()):
    service = GameService()
    runtime = service.create_match(
        player_ids=list(contributions),
        starting_stack=10_000,
        small_blind=5,
        big_blind=10,
        turn_timeout_seconds=3600,
        wait_for_players=False,
    )
    for seat in runtime.players:
        seat.curr_balance = 0
        seat.hand_contribution = contributions[seat.player_id]
        seat.is_folded = seat.player_id in folded
        seat.cards = [card(c) for c in hands[seat.player_id]]
    runtime.engine.pot = sum(contributions.values())
    runtime.engine.board.cards = [card(c) for c in board]
    runtime.engine.board.revealed_cards = 0
    event = settle_showdown(runtime)
    stacks = {seat.player_id: seat.curr_balance for seat in runtime.players}
    return event, stacks


BOARD = ["2S", "7D", "9C", "JH", "3D"]


def test_short_stack_with_best_hand_wins_only_the_main_pot():
    event, stacks = showdown(
        {"short": 100, "big1": 500, "big2": 500},
        {"short": ["AS", "AH"], "big1": ["KS", "KH"], "big2": ["QS", "QH"]},
        BOARD,
    )
    assert stacks == {"short": 300, "big1": 800, "big2": 0}
    winnings = {r["player_id"]: r["winnings"] for r in event["results"]}
    assert winnings == stacks
    assert event["pots"] == [
        {"amount": 300, "winners": ["short"]},
        {"amount": 800, "winners": ["big1"]},
    ]


def test_tied_side_pot_splits_and_chips_are_conserved():
    _, stacks = showdown(
        {"short": 100, "big1": 501, "big2": 501},
        {"short": ["AS", "AH"], "big1": ["KS", "QH"], "big2": ["KD", "QC"]},
        BOARD,
    )
    assert stacks["short"] == 300
    assert sorted([stacks["big1"], stacks["big2"]]) == [401, 401]
    assert sum(stacks.values()) == 1102


@pytest.mark.parametrize("seed", range(50))
def test_random_all_in_play_never_creates_or_loses_chips(seed):
    import asyncio
    import random

    rng = random.Random(seed)
    stacks = {"p0": 300, "p1": 750, "p2": 1200, "p3": 90}
    total = sum(stacks.values())

    async def scenario():
        service = GameService()
        runtime = service.create_match(
            player_ids=list(stacks),
            starting_stack=1,
            small_blind=5,
            big_blind=10,
            turn_timeout_seconds=3600,
            wait_for_players=False,
            max_hands=60,
        )
        for seat in runtime.players:
            seat.curr_balance = stacks[seat.player_id]
        await service.start_match(runtime.match_id, force=True)
        for _ in range(5000):
            if runtime.status == "finished":
                break
            state = service.get_public_state(runtime.match_id)
            actor = state.get("current_player_id")
            if actor is None:
                break
            view = service.get_public_state(runtime.match_id, viewer_id=actor)
            legal = view["legal_actions"]
            roll = rng.random()
            if "raise_to" in legal and roll < 0.3:
                action, amount = "raise_to", view["max_raise_to"]
            elif "bet" in legal and roll < 0.3:
                action, amount = "bet", view["max_raise_to"]
            elif "fold" in legal and roll < 0.4 and "check" not in legal:
                action, amount = "fold", None
            else:
                action = "check" if "check" in legal else "call"
                amount = None
            await service.submit_action(
                match_id=runtime.match_id,
                player_id=actor,
                action=action,
                amount=amount,
                turn_id=state["turn_id"],
            )
            on_table = sum(s.curr_balance for s in runtime.players)
            assert on_table + runtime.engine.pot == total
        return runtime

    runtime = asyncio.run(scenario())
    assert sum(s.curr_balance for s in runtime.players) == total


def _three_handed(stacks):
    service = GameService()
    runtime = service.create_match(
        player_ids=list(stacks),
        starting_stack=1,
        small_blind=5,
        big_blind=10,
        turn_timeout_seconds=3600,
        wait_for_players=False,
    )
    for seat in runtime.players:
        seat.curr_balance = stacks[seat.player_id]
    return service, runtime


def test_short_stack_may_raise_all_in_for_less_than_a_full_raise():
    import asyncio

    from game.action_engine import apply_action

    service, runtime = _three_handed({"a": 1000, "b": 1000, "c": 1000})

    async def scenario():
        await service.start_match(runtime.match_id, force=True)

    asyncio.run(scenario())
    engine = runtime.engine
    # Put the actor 45 chips behind a 30 bet: calling costs 30, a full
    # min-raise needs 50, so 45 is a short all-in raise.
    engine.call_amount = 30
    runtime.min_raise_size = 20
    actor = runtime.players[engine.turn_index]
    actor.curr_bet_amount = 0
    actor.curr_balance = 45

    apply_action(runtime, engine.turn_index, "raise_to", 45)

    assert actor.curr_balance == 0 and actor.is_all_in
    assert engine.call_amount == 45
    # A short all-in does not change the size the next full raise needs.
    assert runtime.min_raise_size == 20


def test_all_in_bet_below_the_big_blind_is_allowed():
    import asyncio

    from game.action_engine import apply_action

    service, runtime = _three_handed({"a": 1000, "b": 1000, "c": 1000})

    async def scenario():
        await service.start_match(runtime.match_id, force=True)

    asyncio.run(scenario())
    engine = runtime.engine
    engine.call_amount = 0
    actor = runtime.players[engine.turn_index]
    actor.curr_bet_amount = 0
    actor.curr_balance = 6

    apply_action(runtime, engine.turn_index, "bet", 6)

    assert actor.curr_balance == 0 and engine.call_amount == 6
