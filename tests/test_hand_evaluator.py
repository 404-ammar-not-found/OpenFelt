"""Hand ranking: categories, tiebreaks and best-of-seven selection."""

from __future__ import annotations

import pytest

from game.poker_hand_evaluator import evaluate_best_hand


def score(cards: str):
    return evaluate_best_hand(cards.split())


@pytest.mark.parametrize(
    "cards, name, tiebreak",
    [
        ("AS KS QS JS TS", "Straight Flush", (14,)),
        ("5H 4H 3H 2H AH", "Straight Flush", (5,)),
        ("9C 9D 9H 9S 2C", "Four of a Kind", (9, 2)),
        ("3C 3D 3H KS KC", "Full House", (3, 13)),
        ("2D 7D 9D JD KD", "Flush", (13, 11, 9, 7, 2)),
        ("TC JD QH KS AC", "Straight", (14,)),
        ("AC 2D 3H 4S 5C", "Straight", (5,)),
        ("7C 7D 7H KS 2C", "Three of a Kind", (7, 13, 2)),
        ("4C 4D JH JS AC", "Two Pair", (11, 4, 14)),
        ("QC QD 2H 5S 9C", "One Pair", (12, 9, 5, 2)),
        ("2C 5D 9H JS KC", "High Card", (13, 11, 9, 5, 2)),
    ],
)
def test_categorises_five_cards(cards, name, tiebreak):
    (_, got_tiebreak), got_name = score(cards)
    assert (got_name, got_tiebreak) == (name, tiebreak)


# Each hand beats the one after it.
LADDER = [
    "AS KS QS JS TS",  # royal flush
    "5H 4H 3H 2H AH",  # wheel straight flush
    "9C 9D 9H 9S 2C",  # quads
    "3C 3D 3H KS KC",  # full house
    "2D 7D 9D JD KD",  # flush
    "TC JD QH KS AC",  # broadway
    "AC 2D 3H 4S 5C",  # wheel: the lowest straight
    "7C 7D 7H KS 2C",  # trips
    "4C 4D JH JS AC",  # two pair
    "QC QD 2H 5S 9C",  # pair
    "AC KD 9H 5S 3C",  # ace high
]


@pytest.mark.parametrize("higher, lower", list(zip(LADDER, LADDER[1:])))
def test_ranks_are_ordered(higher, lower):
    assert score(higher)[0] > score(lower)[0]


@pytest.mark.parametrize(
    "winner, loser",
    [
        ("6S 5D 4H 3C 2S", "AC 2D 3H 4S 5C"),  # six-high beats the wheel
        ("KC KD 7H 5S 3C", "KH KS 7D 5C 2D"),  # last kicker decides
        ("8C 8D 8H 2S 2C", "7C 7D 7H AS AC"),  # full house: trips first
        ("JC JD 4H 4S 2C", "JH JS 3H 3S AC"),  # second pair beats kicker
        ("AD QD 9D 6D 4D", "AH QH 9H 6H 3H"),  # flush: fifth card counts
    ],
)
def test_tiebreaks(winner, loser):
    assert score(winner)[0] > score(loser)[0]


def test_identical_ranks_in_other_suits_tie():
    assert score("AS KD 9H 5C 3C")[0] == score("AH KS 9D 5S 3D")[0]


@pytest.mark.parametrize(
    "seven, name",
    [
        # Board straight, but the hole cards make a flush.
        ("2H 9H 5H 6H 7D 8S KH", "Flush"),
        # Two trips in seven cards make a full house.
        ("QC QD QH 4S 4C 4D 9H", "Full House"),
        # Three pairs: only the best two count.
        ("AC AD KC KD 2S 2H 7C", "Two Pair"),
        # Six-card straight plays the top five.
        ("4C 5D 6H 7S 8C 9D 2H", "Straight"),
    ],
)
def test_picks_best_five_of_seven(seven, name):
    assert score(seven)[1] == name


def test_three_pairs_keep_the_best_kicker():
    # AA KK with a 7 kicker, not the third pair's 2.
    (_, tiebreak), _ = score("AC AD KC KD 2S 2H 7C")
    assert tiebreak == (14, 13, 7)


def test_six_card_straight_takes_the_high_end():
    (_, tiebreak), _ = score("4C 5D 6H 7S 8C 9D 2H")
    assert tiebreak == (9,)


def test_wrap_around_is_not_a_straight():
    assert score("QC KD AH 2S 3C")[1] == "High Card"
