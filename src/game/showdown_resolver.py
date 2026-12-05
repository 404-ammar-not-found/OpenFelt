from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Tuple

from .match_runtime import MatchRuntime
from .player import Player
from .poker_card import cards_to_codes
from .poker_hand_evaluator import evaluate_best_hand


def settle_fold_win(runtime: MatchRuntime) -> Dict[str, Any]:
    winner = next(seat for seat in runtime.players if not seat.is_folded)
    winnings = runtime.engine.pot
    winner.curr_balance += winnings

    results = []
    for seat in runtime.players:
        is_winner = seat.player_id == winner.player_id
        results.append(
            {
                "player_id": seat.player_id,
                "hand": "Won by Fold" if is_winner else "Folded",
                "winnings": winnings if is_winner else 0,
            }
        )

    runtime.engine.curr_street = "showdown"
    runtime.engine.pot = 0

    return {
        "type": "showdown",
        "match_id": runtime.match_id,
        "results": results,
    }


def build_pots(
    contributions: Mapping[str, int], live: Iterable[str]
) -> List[Tuple[int, List[str]]]:
    """Splits the hand's chips into a main pot and side pots.

    Each live player can win from every other player at most what they put
    in themselves. So the chips are cut into layers at each distinct live
    contribution: a layer holds what every player (folded or not) put in
    between the previous level and this one, and only live players who
    reached this level may win it. A top layer that only one player
    reached is their own uncalled bet, which returns to them.

    Returns ``(amount, eligible_player_ids)`` pairs, main pot first, with
    ids in ``contributions`` order. Layers with identical eligibility are
    merged, so equal stacks produce a single pot.
    """
    live_ids = set(live)
    levels = sorted({contributions[pid] for pid in live_ids})
    pots: List[Tuple[int, List[str]]] = []
    previous = 0
    for level in levels:
        amount = sum(
            min(chips, level) - min(chips, previous)
            for chips in contributions.values()
        )
        eligible = [
            pid
            for pid, chips in contributions.items()
            if pid in live_ids and chips >= level
        ]
        if pots and pots[-1][1] == eligible:
            pots[-1] = (pots[-1][0] + amount, eligible)
        elif amount:
            pots.append((amount, eligible))
        previous = level
    # A folded player can only have out-bet every live player if a live
    # player re-raised them, so this is normally zero. Adding it to the
    # last pot keeps chips conserved if that invariant is ever broken.
    leftover = sum(contributions.values()) - sum(a for a, _ in pots)
    if leftover and pots:
        pots[-1] = (pots[-1][0] + leftover, pots[-1][1])
    return pots


def settle_showdown(runtime: MatchRuntime) -> Dict[str, Any]:
    """Reveals the board, ranks every live hand and pays each pot.

    Every pot from ``build_pots`` goes to the best hand among the players
    eligible for it, so an all-in short stack can win only the main pot.
    Tied winners split a pot evenly. Odd chips go one each to the tied
    winners nearest the button's left, as in a live casino.
    """
    board = runtime.engine.board
    while board.revealed_cards < len(board.cards):
        board.reveal_card()

    board_codes = cards_to_codes(runtime.engine.board.get_revealed_cards())
    contenders = [seat for seat in runtime.players if not seat.is_folded]
    scored: List[Tuple[Player, Tuple[int, Tuple[int, ...]], str]] = []

    for seat in contenders:
        score, hand_name = evaluate_best_hand(
            cards_to_codes(seat.cards) + board_codes
        )
        scored.append((seat, score, hand_name))

    scores = {seat.player_id: score for seat, score, _ in scored}
    seat_index = {
        seat.player_id: index for index, seat in enumerate(runtime.players)
    }
    count = len(runtime.players)
    dealer = runtime.engine.dealer_index

    def left_of_button(player_id: str) -> int:
        return (seat_index[player_id] - dealer - 1) % count

    contributions = {
        seat.player_id: seat.hand_contribution for seat in runtime.players
    }
    winnings = {player_id: 0 for player_id in scores}
    pots = []
    for amount, eligible in build_pots(contributions, scores):
        best = max(scores[player_id] for player_id in eligible)
        pot_winners = sorted(
            (pid for pid in eligible if scores[pid] == best),
            key=left_of_button,
        )
        share, odd_chips = divmod(amount, len(pot_winners))
        for index, player_id in enumerate(pot_winners):
            winnings[player_id] += share + (1 if index < odd_chips else 0)
        pots.append({"amount": amount, "winners": pot_winners})

    for seat, _, _ in scored:
        seat.curr_balance += winnings[seat.player_id]

    scored.sort(key=lambda item: item[1], reverse=True)
    results = [
        {
            "player_id": seat.player_id,
            "hand": hand_name,
            "winnings": winnings[seat.player_id],
        }
        for seat, _, hand_name in scored
    ]

    for seat in runtime.players:
        if seat.is_folded:
            results.append(
                {
                    "player_id": seat.player_id,
                    "hand": "Folded",
                    "winnings": 0,
                }
            )

    runtime.engine.curr_street = "showdown"
    runtime.engine.pot = 0

    return {
        "type": "showdown",
        "match_id": runtime.match_id,
        "results": results,
        "board": board_codes,
        "pots": pots,
    }
