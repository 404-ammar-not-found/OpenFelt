from .poker_card import PokerCard


class PokerBoard:
    """All five community cards, dealt face down and revealed by street.

    The board is dealt in full at the start of the hand, so every viewer
    must be given ``get_revealed_cards`` and never ``cards``.
    """

    def __init__(self):
        self.cards = []
        self.revealed_cards = 0

    def add_card(self, card: PokerCard):
        assert len(self.cards) < 5
        self.cards.append(card)

    def add_cards(self, cards):
        assert len(self.cards) < 5
        for card in cards:
            self.add_card(card)

    def reveal_card(self):
        assert self.revealed_cards < len(self.cards)
        self.revealed_cards += 1

    def reveal_cards(self, count: int):
        if count < 0:
            raise ValueError("count must be non-negative")
        for _ in range(count):
            self.reveal_card()

    def get_revealed_cards(self):
        return self.cards[: self.revealed_cards]
