from __future__ import annotations

from typing import Any, Dict, Optional

from .action_engine import legal_actions, min_raise_to
from .match_runtime import MatchRuntime
from .poker_card import cards_to_codes


def build_public_state(
    runtime: MatchRuntime,
    viewer_id: Optional[str],
    current_actor_index: Optional[int],
) -> Dict[str, Any]:
    """State with hole cards redacted except ``viewer_id``'s own.

    Holds only what a seated player could see at a real table: stacks,
    bets, folds, the pot and the dealt community cards. ``viewer_id`` is
    trusted as given, so a server caller must take it from the request's
    API key and never from a client-supplied parameter.
    """
    players_state = []
    for seat in runtime.players:
        entry: Dict[str, Any] = {
            "id": seat.player_id,
            "stack": seat.curr_balance,
            "bet": seat.curr_bet_amount,
            "folded": seat.is_folded,
            "all_in": seat.is_all_in,
            "eliminated": seat.is_eliminated,
        }
        if viewer_id is not None and viewer_id == seat.player_id:
            entry["hole_cards"] = cards_to_codes(seat.cards)
        players_state.append(entry)

    current_player_id = None
    if current_actor_index is not None:
        current_player_id = runtime.players[current_actor_index].player_id

    state: Dict[str, Any] = {
        "players": players_state,
        "pot": runtime.engine.pot,
        "board": cards_to_codes(runtime.engine.board.get_revealed_cards()),
        "street": runtime.engine.curr_street,
        "status": runtime.status,
        "current_player_id": current_player_id,
        "turn_id": runtime.turn_id,
        "hand_number": runtime.engine.hand_number,
    }

    if (
        viewer_id is not None
        and current_player_id == viewer_id
        and runtime.status == "running"
        and current_actor_index is not None
    ):
        state["legal_actions"] = legal_actions(runtime, current_actor_index)
        state["min_raise_to"] = min_raise_to(runtime, current_actor_index)
        seat = runtime.players[current_actor_index]
        state["max_raise_to"] = seat.curr_bet_amount + seat.curr_balance

    return state


def build_admin_state(
    runtime: MatchRuntime,
    current_actor_index: Optional[int],
) -> Dict[str, Any]:
    players = [
        {
            "id": seat.player_id,
            "stack": seat.curr_balance,
            "bet": seat.curr_bet_amount,
            "folded": seat.is_folded,
            "all_in": seat.is_all_in,
            "eliminated": seat.is_eliminated,
            "hole_cards": cards_to_codes(seat.cards),
        }
        for seat in runtime.players
    ]

    return {
        "match_id": runtime.match_id,
        "players": players,
        "pot": runtime.engine.pot,
        "board": cards_to_codes(runtime.engine.board.get_revealed_cards()),
        "street": runtime.engine.curr_street,
        "status": runtime.status,
        "dealer_index": runtime.engine.dealer_index,
        "hand_number": runtime.engine.hand_number,
        "acting_index": current_actor_index,
        "turn_id": runtime.turn_id,
        "event_log_limit": runtime.event_log_limit,
        "winner_ids": list(runtime.winner_ids),
        "end_reason": runtime.end_reason,
        "paused_at": runtime.paused_at,
        "paused_by": runtime.paused_by,
        "pause_reason": runtime.pause_reason,
        "resumed_at": runtime.resumed_at,
    }
