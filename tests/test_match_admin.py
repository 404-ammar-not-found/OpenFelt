"""Admin lifecycle: pause, resume, end, and the turn clock."""

from __future__ import annotations

import asyncio

import pytest
from match_driver import act, actor, new_match, stacks

from game.game_domain_models import InvalidActionError, MatchStateError
from game.game_service_core import GameService


class TestEndMatch:
    def test_refund_returns_every_chip_committed_this_hand(self):
        # Preflop chips sit in the pot from an earlier street; a refund
        # that only returns this street's bets would lose them.
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            await act(service, runtime, "call")
            await act(service, runtime, "call")
            await act(service, runtime, "check")
            assert runtime.engine.curr_street == "flop"
            await act(service, runtime, "bet", 100)
            await service.end_match(
                runtime.match_id, "admin", "fire", "refund_committed"
            )
            return runtime

        runtime = asyncio.run(scenario())

        assert stacks(runtime) == {"a": 1000, "b": 1000, "c": 1000}
        assert runtime.engine.pot == 0

    def test_terminate_as_is_stops_play(self):
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            await service.end_match(
                runtime.match_id, "admin", "stop", "terminate_as_is"
            )
            with pytest.raises(MatchStateError):
                await act(service, runtime, "call")
            with pytest.raises(MatchStateError):
                await service.end_match(
                    runtime.match_id, "admin", "again", "terminate_as_is"
                )
            return runtime

        runtime = asyncio.run(scenario())

        assert runtime.status == "finished"
        assert runtime.end_reason == "stop"
        assert [a["action"] for a in runtime.admin_actions] == ["end"]

    def test_ending_fires_match_ended_callback_once(self):
        ended = []

        async def on_end(runtime):
            ended.append(runtime.match_id)

        async def scenario():
            service = GameService()
            service.set_match_ended_handler(on_end)
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            await service.end_match(
                runtime.match_id, "admin", None, "terminate_as_is"
            )
            return runtime

        runtime = asyncio.run(scenario())

        assert ended == [runtime.match_id]


class TestPauseResume:
    def test_paused_match_rejects_actions(self):
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            await service.pause_match(runtime.match_id, "admin", "break")
            with pytest.raises(MatchStateError):
                await act(service, runtime, "call")
            return runtime

        runtime = asyncio.run(scenario())

        assert runtime.status == "paused"
        assert runtime.paused_by == "admin"
        assert runtime.turn_task is None

    def test_resume_reissues_the_same_turn_under_a_new_id(self):
        async def scenario():
            service = GameService()
            runtime = new_match(service)
            await service.start_match(runtime.match_id)
            who, old_turn = actor(runtime), runtime.turn_id
            await service.pause_match(runtime.match_id, "admin", None)
            await service.resume_match(runtime.match_id, "admin", None)
            assert actor(runtime) == who
            assert runtime.turn_id == old_turn + 1
            with pytest.raises(InvalidActionError, match="Stale"):
                await service.submit_action(
                    match_id=runtime.match_id,
                    player_id=who,
                    action="call",
                    amount=None,
                    turn_id=old_turn,
                )
            await act(service, runtime, "call")
            return runtime

        runtime = asyncio.run(scenario())

        assert runtime.status == "running"

    @pytest.mark.parametrize(
        "operation", ["pause_match", "resume_match"], ids=["pause", "resume"]
    )
    def test_wrong_state_is_rejected(self, operation):
        async def scenario():
            service = GameService()
            runtime = new_match(service)  # still waiting
            if operation == "resume_match":
                await service.start_match(runtime.match_id)
            with pytest.raises(MatchStateError):
                await getattr(service, operation)(
                    runtime.match_id, "admin", None
                )

        asyncio.run(scenario())


class TestTurnClock:
    def _expire_first_turn(self, prepare):
        async def scenario():
            service = GameService()
            # One hand, or the zero clock would cascade through hands
            # until the capped log evicts the turn under test.
            runtime = new_match(service, players=("a", "b"), max_hands=1)
            await service.start_match(runtime.match_id)
            await prepare(service, runtime)
            runtime.turn_timeout_seconds = 0
            who = actor(runtime)
            service._timeout_manager.schedule(
                runtime, who, runtime.turn_id, runtime.turn_timeout_seconds
            )
            await asyncio.sleep(0.05)
            return runtime, who

        runtime, who = asyncio.run(scenario())
        # Later turns of the hand also expire, so read only the action
        # logged straight after the first timeout.
        log = list(runtime.action_log)
        first = next(i for i, e in enumerate(log) if e["type"] == "timeout")
        assert log[first]["player_id"] == who
        response = log[first + 1]
        return response["player_id"], response["action"]

    def test_expired_turn_facing_a_bet_folds(self):
        async def nothing(service, runtime):
            pass

        # Heads-up the button acts first, facing the big blind.
        assert self._expire_first_turn(nothing) == ("a", "fold")

    def test_expired_turn_with_nothing_to_call_checks(self):
        async def limp(service, runtime):
            await act(service, runtime, "call")  # button limps; BB option

        assert self._expire_first_turn(limp) == ("b", "check")
