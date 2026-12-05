from .poker_card import PokerCard


class Player:
    def __init__(self, curr_balance, player_id):
        # Persist across hands.
        self.player_id = player_id
        self.cards = []
        self.curr_balance = curr_balance
        self.is_all_in = False
        self.is_eliminated = False
        # Chips put in across every street of the current hand. Showdown
        # needs this to build side pots, because curr_bet_amount resets
        # each street.
        self.hand_contribution = 0

        # Reset by reset_street, except is_folded, which lasts the whole hand.
        self.is_folded = False
        self.has_moved = False
        self.curr_bet_amount = 0

    def add_card(self, new_card: PokerCard):
        assert len(self.cards) < 2
        self.cards.append(new_card)

    def can_play_turn(self, call_amount):
        """Whether the street must still wait on this player.

        A street ends once every seat that can act has moved at least once
        and matched ``call_amount``. Folded and all-in seats never act, so
        callers must filter them out first.
        """
        assert not self.is_folded
        assert not self.is_all_in

        if not self.has_moved:
            return True

        if call_amount > self.curr_bet_amount:
            return True

        return False

    def call_bet(self, call_amount):
        assert call_amount >= self.curr_bet_amount
        amount_to_bet = call_amount - self.curr_bet_amount
        self._make_bet(amount_to_bet)
        return amount_to_bet

    def fold(self):
        self.is_folded = True
        return 0

    def check(self, call_amount):
        assert call_amount == self.curr_bet_amount
        return 0

    def all_in(self):
        amount_to_bet = self.curr_balance
        self._make_bet(amount_to_bet)
        return amount_to_bet

    def play_blind(self, blind_amount):
        self._make_bet(blind_amount)

    def commit_chips(self, amount):
        if amount < 0:
            raise ValueError("amount must be non-negative")
        self._make_bet(amount)
        return amount

    def reset_street(self):
        self.has_moved = False
        self.curr_bet_amount = 0

    def reset_for_new_hand(self):
        self.cards = []
        self.hand_contribution = 0
        self.is_folded = False
        self.has_moved = False
        self.curr_bet_amount = 0
        # A seat with no chips starts the hand all-in so it is never asked
        # to act. Busted seats are additionally folded by runtime_flow.
        self.is_all_in = self.curr_balance == 0

    def _make_bet(self, bet):
        assert self.curr_balance >= bet

        self.curr_balance -= bet
        self.curr_bet_amount += bet
        self.hand_contribution += bet

        if self.curr_balance == 0:
            self.is_all_in = True
