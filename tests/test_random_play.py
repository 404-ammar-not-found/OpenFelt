"""Random play with junk input: the engine's invariants hold every step.

A wider version of this found that string and fractional amounts crashed
the engine or turned every stack into a float.
"""

from __future__ import annotations

import asyncio
import random

import pytest

from game.game_domain_models import InvalidActionError, MatchStateError
from game.game_service_core import GameService

JUNK_ACTIONS = ["fold", "check", "call", "bet", "raise_to", "allin", ""]
JUNK_AMOUNTS = [None, -5, 0, 1, 10**12, 2.5, "50", True]


def snapshot(runtime):
    return (
        [seat.curr_balance for seat in runtime.players],
        runtime.engine.pot,
        runtime.turn_id,
    )


@pytest.mark.parametrize("seed", range(40))
def test_random_play_keeps_the_invariants(seed):
    rng = random.Random(seed)
    random.seed(seed)  # the deck shuffle
    n = rng.randint(2, 9)
    stacks = [rng.choice([1, 10, 20, 30, 200, 1000]) for _ in range(n)]
    total = sum(stacks)

    async def scenario():
        service = GameService()
        runtime = service.create_match(
            player_ids=[f"p{i}" for i in range(n)],
            starting_stack=1,
            small_blind=5,
            big_blind=10,
            turn_timeout_seconds=3600,
            wait_for_players=False,
            max_hands=30,
            blind_increase_every_hands=rng.choice([None, 3]),
        )
        for seat, stack in zip(runtime.players, stacks):
            seat.curr_balance = stack
        await service.start_match(runtime.match_id, force=True)
        for _ in range(3000):
            if runtime.status == "finished":
                return runtime
            state = service.get_public_state(runtime.match_id)
            actor = state["current_player_id"]
            view = service.get_public_state(runtime.match_id, viewer_id=actor)
            if rng.random() < 0.7:
                action = rng.choice(view["legal_actions"])
                amount = (
                    view["max_raise_to"]
                    if action in ("bet", "raise_to")
                    else None
                )
                turn_id = state["turn_id"]
            else:
                action = rng.choice(JUNK_ACTIONS)
                amount = rng.choice(JUNK_AMOUNTS)
                turn_id = rng.choice([state["turn_id"], 0, "1", 1.0])
            before = snapshot(runtime)
            try:
                await service.submit_action(
                    match_id=runtime.match_id,
                    player_id=actor,
                    action=action,
                    amount=amount,
                    turn_id=turn_id,
                )
            except (InvalidActionError, MatchStateError):
                assert snapshot(runtime) == before
            balances = [seat.curr_balance for seat in runtime.players]
            assert all(type(chips) is int and chips >= 0 for chips in balances)
            assert sum(balances) + runtime.engine.pot == total
        raise AssertionError("match did not finish")

    runtime = asyncio.run(scenario())
    assert sum(seat.curr_balance for seat in runtime.players) == total
