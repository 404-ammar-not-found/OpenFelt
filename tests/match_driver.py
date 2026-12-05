"""Helpers that drive a real GameService match one action at a time."""

from __future__ import annotations

from game.game_service_core import GameService
from game.runtime_flow import current_actor_index


def new_match(service: GameService, players=("a", "b", "c"), **settings):
    """Seats ``players`` (button first) at 1000 chips, blinds 10/20."""
    settings = {
        "starting_stack": 1000,
        "small_blind": 10,
        "big_blind": 20,
        "turn_timeout_seconds": 3600,
        "wait_for_players": False,
        **settings,
    }
    return service.create_match(player_ids=list(players), **settings)


def actor(runtime) -> str:
    return runtime.players[current_actor_index(runtime)].player_id


async def act(service, runtime, action, amount=None):
    """Submits ``action`` for whoever is to act, with the live turn id."""
    await service.submit_action(
        match_id=runtime.match_id,
        player_id=actor(runtime),
        action=action,
        amount=amount,
        turn_id=runtime.turn_id,
    )


def stacks(runtime):
    return {s.player_id: s.curr_balance for s in runtime.players}
