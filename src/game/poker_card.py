from __future__ import annotations

from typing import Iterable, List

CARD_MIN_NUMBER = 1
CARD_MAX_NUMBER = 13
CARD_SUIT_NAMES = ("spades", "clubs", "hearts", "diamonds")

RANKS = "23456789TJQKA"
RANK_TO_VALUE = {rank: index for index, rank in enumerate(RANKS, start=2)}

_SUIT_TO_CODE = {
    "spades": "S",
    "clubs": "C",
    "hearts": "H",
    "diamonds": "D",
}

_RANK_TO_CODE = {
    1: "A",
    10: "T",
    11: "J",
    12: "Q",
    13: "K",
}


class PokerCard:
    def __init__(self, card_number: int, card_suit: str):
        """``card_number`` runs from 1 (Ace) to 13 (King).

        The Ace is stored low here; the evaluator maps it to 14 through
        ``card_to_code`` and treats A-2-3-4-5 as a straight separately.
        """
        assert CARD_MIN_NUMBER <= card_number <= CARD_MAX_NUMBER
        assert card_suit in CARD_SUIT_NAMES

        self.card_number = card_number
        self.card_suit = card_suit

    def get_str(self):
        """Debug form such as ``spades_1``; the API uses ``card_to_code``."""
        return f"{self.card_suit}_{self.card_number}"


def card_to_code(card: PokerCard) -> str:
    """Two-character code such as ``AS`` or ``TD``, used by the API and the
    hand evaluator."""
    rank_code = _RANK_TO_CODE.get(card.card_number, str(card.card_number))
    suit_code = _SUIT_TO_CODE[card.card_suit]
    return f"{rank_code}{suit_code}"


def cards_to_codes(cards: Iterable[PokerCard]) -> List[str]:
    return [card_to_code(card) for card in cards]
