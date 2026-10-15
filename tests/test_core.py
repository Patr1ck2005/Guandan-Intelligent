"""Tests for Guandan game engine core components."""

import random
from guandan.card import Card, Rank, Suit
from guandan.combo import Combo, ComboType
from guandan.combo_parser import ComboParser
from guandan.combo_compare import can_beat
from guandan.combo_finder import ComboFinder
from guandan.deck import Deck
from guandan.rules import RulesEngine, PlayLegality
from guandan.table import TableState
from guandan.game import Game
from guandan.score import calculate_result, advance_level, is_game_won
from guandan.ai.agent import RandomAgent, FirstPlayAgent


# ---------------------------------------------------------------------------
# Card tests
# ---------------------------------------------------------------------------

def test_card_encoding():
    """Card IDs 0-107 map correctly."""
    assert Card.from_id(0) == Card(id=0, rank=Rank.TWO, suit=Suit.CLUBS, deck=0)
    assert Card.from_id(52).rank == Rank.SMALL_JOKER
    assert Card.from_id(53).rank == Rank.BIG_JOKER
    assert Card.from_id(54) == Card(id=54, rank=Rank.TWO, suit=Suit.CLUBS, deck=1)
    assert Card.from_id(107).rank == Rank.BIG_JOKER
    print("  PASS test_card_encoding")


def test_wild_detection():
    """Heart-suit level card is wild."""
    # At level 2, only H2 is wild
    wild_ids = [i for i in range(108) if Card.from_id(i).is_wild(2)]
    assert len(wild_ids) == 2
    assert all(Card.from_id(i).suit == Suit.HEARTS for i in wild_ids)
    assert all(Card.from_id(i).rank == Rank.TWO for i in wild_ids)

    # At level 5, only H5 is wild
    wild_ids_5 = [i for i in range(108) if Card.from_id(i).is_wild(5)]
    assert len(wild_ids_5) == 2
    assert all(Card.from_id(i).suit == Suit.HEARTS for i in wild_ids_5)
    assert all(Card.from_id(i).rank == Rank.FIVE for i in wild_ids_5)
    print("  PASS test_wild_detection")


# ---------------------------------------------------------------------------
# Combo parser tests
# ---------------------------------------------------------------------------

def _c(idx): return Card.from_id(idx)
def _cards(indices): return [_c(i) for i in indices]
def _find_cards(rank, suit=None, count=1, level=2):
    """Find card IDs matching criteria."""
    result = []
    for i in range(108):
        c = _c(i)
        if c.rank == rank and not c.is_wild(level):
            if suit is None or c.suit == suit:
                result.append(i)
                if len(result) >= count:
                    break
    return result


def test_parser_singles():
    parser = ComboParser(level=2)
    combo = parser.parse(_cards([0]))
    assert combo.combo_type == ComboType.SINGLE
    assert combo.main_rank == Rank.TWO
    assert combo.length == 1
    print("  PASS test_parser_singles")


def test_parser_pairs():
    parser = ComboParser(level=2)
    # Natural pair
    ids = _find_cards(Rank.FIVE, count=2)
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.PAIR
    assert combo.main_rank == Rank.FIVE

    # Wild pair: C2 + H2(wild) at level 2
    c2 = _find_cards(Rank.TWO, suit=Suit.CLUBS, count=1)
    h2 = [i for i in range(108) if _c(i).is_wild(2)][0]
    combo = parser.parse(_cards(c2 + [h2]))
    assert combo.combo_type == ComboType.PAIR
    assert combo.main_rank == Rank.TWO
    assert len(combo.wild_indices) == 1
    print("  PASS test_parser_pairs")


def test_parser_triples():
    parser = ComboParser(level=2)
    ids = _find_cards(Rank.NINE, count=3)
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.TRIPLE
    assert combo.main_rank == Rank.NINE
    print("  PASS test_parser_triples")


def test_parser_triple_side():
    parser = ComboParser(level=2)
    # Triple+Single: now illegal in Guandan (掼蛋不允许三带一)
    triple_ids = _find_cards(Rank.FIVE, count=3)
    single_ids = _find_cards(Rank.EIGHT, count=1)
    combo = parser.parse(_cards(triple_ids + single_ids))
    assert combo is None, "三带一 should be illegal"

    # Triple+Pair: 3 of rank K + 2 of rank 3
    triple_ids = _find_cards(Rank.K, count=3)
    pair_ids = _find_cards(Rank.THREE, count=2)
    combo = parser.parse(_cards(triple_ids + pair_ids))
    assert combo.combo_type == ComboType.TRIPLE_PAIR
    assert combo.main_rank == Rank.K
    print("  PASS test_parser_triple_side")


def test_parser_straight():
    parser = ComboParser(level=2)
    # Straight 3,4,5,6,7 (different suits to avoid straight flush)
    ids = []
    for i, rank in enumerate([3, 4, 5, 6, 7]):
        suit = Suit((i % 4))  # different suits
        cid = _find_cards(Rank(rank), suit=suit, count=1)[0]
        ids.append(cid)
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.STRAIGHT
    assert combo.main_rank == Rank.SEVEN
    assert combo.length == 5

    # Straight with wild: 3,4,wild,6,7 (wild fills 5)
    ids2 = []
    for rank in [3, 4, 6, 7]:
        ids2.append(_find_cards(Rank(rank), count=1)[0])
    h2 = [i for i in range(108) if _c(i).is_wild(2)][0]
    ids2.append(h2)
    combo = parser.parse(_cards(ids2))
    assert combo.combo_type == ComboType.STRAIGHT
    assert combo.main_rank == Rank.SEVEN
    assert len(combo.wild_indices) == 1
    print("  PASS test_parser_straight")


def test_parser_consecutive_pairs():
    parser = ComboParser(level=2)
    # 3,3,4,4,5,5
    ids = []
    for rank in [3, 3, 4, 4, 5, 5]:
        existing = sum(1 for x in ids if _c(x).rank == Rank(rank))
        cid = _find_cards(Rank(rank), count=existing + 1)[existing]
        ids.append(cid)
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.CONSECUTIVE_PAIRS
    assert combo.main_rank == Rank.FIVE
    assert combo.length == 6
    print("  PASS test_parser_consecutive_pairs")


def test_parser_consecutive_triples():
    parser = ComboParser(level=2)
    # 3,3,3,4,4,4
    ids = []
    for rank in [3, 3, 3, 4, 4, 4]:
        existing = sum(1 for x in ids if _c(x).rank == Rank(rank))
        cid = _find_cards(Rank(rank), count=existing + 1)[existing]
        ids.append(cid)
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.CONSECUTIVE_TRIPLES
    assert combo.main_rank == Rank.FOUR
    assert combo.length == 6
    print("  PASS test_parser_consecutive_triples")


def test_parser_bomb():
    parser = ComboParser(level=2)
    # 4 of a kind
    ids = _find_cards(Rank.TEN, count=4)
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.NORMAL_BOMB
    assert combo.main_rank == Rank.TEN
    assert combo.length == 4

    # 5 of a kind with wild
    ids = _find_cards(Rank.SEVEN, count=3)
    h2 = [i for i in range(108) if _c(i).is_wild(2)][0]
    combo = parser.parse(_cards(ids + [h2]))
    assert combo.combo_type == ComboType.NORMAL_BOMB
    assert combo.main_rank == Rank.SEVEN
    assert combo.length == 4
    print("  PASS test_parser_bomb")


def test_parser_rocket():
    parser = ComboParser(level=2)
    # Exactly 2 Big Jokers + 2 Small Jokers = 天王炸
    bj_all = [i for i in range(108) if _c(i).rank == Rank.BIG_JOKER]
    sj_all = [i for i in range(108) if _c(i).rank == Rank.SMALL_JOKER]
    assert len(bj_all) == 2 and len(sj_all) == 2
    combo = parser.parse(_cards(bj_all + sj_all))
    assert combo.combo_type == ComboType.ROCKET
    assert combo.length == 4

    # 1 Big + 1 Small is NOT a rocket anymore — it's invalid
    combo = parser.parse(_cards([bj_all[0], sj_all[0]]))
    assert combo is None, f"1BJ+1SJ should be invalid, got {combo}"

    # 2 Big Jokers is still a pair
    combo = parser.parse(_cards(bj_all))
    assert combo.combo_type == ComboType.PAIR
    print("  PASS test_parser_rocket")


def test_parser_straight_flush():
    parser = ComboParser(level=2)
    # 5 cards same suit, consecutive
    ids = []
    for rank in [3, 4, 5, 6, 7]:
        cid = _find_cards(Rank(rank), suit=Suit.CLUBS, count=1)[0]
        ids.append(cid)
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.STRAIGHT_FLUSH
    assert combo.suit == Suit.CLUBS
    print("  PASS test_parser_straight_flush")


def test_finder_response_to_sf_returns_legal_type():
    """pick_response on an SF target must return a higher SF — never a plain
    straight (that was the masked-coercion bug)."""
    from guandan.combo_finder import ComboFinder
    target = _sf(Suit.CLUBS, 3)  # C3-C7 on the table
    # Hand: higher hearts SF H5-H9 + junk
    hand_ids = []
    for rv in range(5, 10):
        hand_ids.append(_find_cards(Rank(rv), suit=Suit.HEARTS, count=1)[0])
    hand_ids += _find_cards(Rank.TWO, count=3)  # junk (2s can't join straights)
    hand = tuple(_cards(hand_ids))
    finder = ComboFinder(hand, 2)
    resp = finder.pick_response(target)
    assert resp is not None
    assert resp.combo_type == ComboType.STRAIGHT_FLUSH, \
        f"Expected SF response, got {resp.combo_type.name}"
    assert resp.main_rank.value > target.main_rank.value
    print("  PASS test_finder_response_to_sf_returns_legal_type")


def test_parser_invalid():
    parser = ComboParser(level=2)
    # Different ranks without valid combo
    combo = parser.parse(_cards([0, 1]))  # C2 + C3
    assert combo is None
    # Empty
    assert parser.parse([]) is None
    print("  PASS test_parser_invalid")


# ---------------------------------------------------------------------------
# Combo comparison tests
# ---------------------------------------------------------------------------

def test_compare_same_type():
    parser = ComboParser(level=2)
    a = parser.parse(_cards(_find_cards(Rank.FIVE, count=2)))
    b = parser.parse(_cards(_find_cards(Rank.THREE, count=2)))
    assert can_beat(a, b)   # pair 5 beats pair 3
    assert not can_beat(b, a)  # pair 3 doesn't beat pair 5
    assert not can_beat(a, a)  # same rank can't beat
    print("  PASS test_compare_same_type")


def test_compare_bomb_vs_nonbomb():
    parser = ComboParser(level=2)
    bomb = parser.parse(_cards(_find_cards(Rank.FOUR, count=4)))
    pair = parser.parse(_cards(_find_cards(Rank.A, count=2)))
    assert can_beat(bomb, pair)  # bomb beats any non-bomb
    assert not can_beat(pair, bomb)  # non-bomb doesn't beat bomb
    print("  PASS test_compare_bomb_vs_nonbomb")


def test_compare_bomb_vs_bomb():
    parser = ComboParser(level=2)
    bomb4_3 = parser.parse(_cards(_find_cards(Rank.THREE, count=4)))
    bomb5_3 = parser.parse(_cards(_find_cards(Rank.THREE, count=5)))
    bomb4_5 = parser.parse(_cards(_find_cards(Rank.FIVE, count=4)))
    # Rocket = 4 jokers (2 Big + 2 Small)
    bj_all = [i for i in range(108) if _c(i).rank == Rank.BIG_JOKER]
    sj_all = [i for i in range(108) if _c(i).rank == Rank.SMALL_JOKER]
    rocket = parser.parse(_cards(bj_all + sj_all))

    assert can_beat(bomb5_3, bomb4_3)  # bigger bomb (5>4)
    assert not can_beat(bomb4_3, bomb5_3)  # smaller doesn't beat bigger
    assert can_beat(bomb4_5, bomb4_3)  # same size, higher rank wins
    assert can_beat(rocket, bomb5_3)  # rocket beats any bomb
    assert not can_beat(bomb5_3, rocket)  # nothing beats rocket
    print("  PASS test_compare_bomb_vs_bomb")


def test_compare_different_nonbomb():
    parser = ComboParser(level=2)
    pair = parser.parse(_cards(_find_cards(Rank.FIVE, count=2)))
    single = parser.parse(_cards(_find_cards(Rank.A, count=1)))
    assert not can_beat(single, pair)  # different non-bomb types can't beat
    assert not can_beat(pair, single)
    print("  PASS test_compare_different_nonbomb")


# ---------------------------------------------------------------------------
# Straight flush hierarchy tests (江苏竞赛规则: 王炸＞同花顺＞炸弹＞一般牌型)
# ---------------------------------------------------------------------------

def _sf(suit: Suit, start_rank: int) -> Combo:
    """Build a 5-card same-suit run starting at start_rank."""
    parser = ComboParser(level=2)
    ids = []
    for rv in range(start_rank, start_rank + 5):
        ids.append(_find_cards(Rank(rv), suit=suit, count=1)[0])
    return parser.parse(_cards(ids))


def test_sf_vs_normal_bomb_ordering():
    """官方规则: 四大天王 > 超过五张数的炸弹 > 同花顺 > 五张数炸弹 > 四张数炸弹.

    The previous version asserted "SF beats ALL normal bombs", which
    contradicts that ordering: a bomb of 6+ cards outranks a straight flush.
    Confirmed against rlcard-guandan's action_compare.py (2026-10-14).
    """
    parser = ComboParser(level=2)
    sf = _sf(Suit.CLUBS, 3)  # C3-C7 straight flush
    bomb4_a = parser.parse(_cards(_find_cards(Rank.A, count=4)))
    bomb5_k = parser.parse(_cards(_find_cards(Rank.K, count=5)))
    bomb8_k = parser.parse(_cards(_find_cards(Rank.K, count=8)))
    assert can_beat(sf, bomb4_a), "SF beats a 4-card bomb"
    assert can_beat(sf, bomb5_k), "SF beats a 5-card bomb"
    assert not can_beat(sf, bomb8_k), "a 6+ card bomb outranks an SF"
    assert not can_beat(bomb4_a, sf)
    assert not can_beat(bomb5_k, sf)
    assert can_beat(bomb8_k, sf)
    print("  PASS test_sf_vs_normal_bomb_ordering")


def test_sequence_length_caps():
    """官方规则: 三连对不可超过 3 对, 钢板不可超过 2 个."""
    parser = ComboParser(level=2)
    three_pairs = []
    for rv in range(9, 12):                       # 99TTJJ
        three_pairs.extend(_find_cards(Rank(rv), count=2))
    assert parser.parse(_cards(three_pairs)).combo_type == \
        ComboType.CONSECUTIVE_PAIRS

    four_pairs = []
    for rv in range(9, 13):                       # 99TTJJQQ — illegal
        four_pairs.extend(_find_cards(Rank(rv), count=2))
    assert parser.parse(_cards(four_pairs)) is None

    two_trips = []
    for rv in range(3, 5):                        # 333444
        two_trips.extend(_find_cards(Rank(rv), count=3))
    assert parser.parse(_cards(two_trips)).combo_type == \
        ComboType.CONSECUTIVE_TRIPLES

    three_trips = []
    for rv in range(3, 6):                        # 333444555 — illegal
        three_trips.extend(_find_cards(Rank(rv), count=3))
    assert parser.parse(_cards(three_trips)) is None
    print("  PASS test_sequence_length_caps")


def test_low_sequences_with_ace_low_and_two():
    """官方规则: 最小顺 A-2-3-4-5, 最小三连对 AA2233; 2 也可入顺.

    Our range(3, ...) generators used to exclude both, so the AI could never
    play or answer them (found by cross-checking a second engine).
    """
    parser = ComboParser(level=2)
    # Mixed suits so the run resolves as a plain STRAIGHT, not a flush.
    a_low = [_find_cards(r, suit=s, count=1)[0] for r, s in
             ((Rank.A, Suit.CLUBS), (Rank.TWO, Suit.DIAMONDS),
              (Rank.THREE, Suit.HEARTS), (Rank.FOUR, Suit.SPADES),
              (Rank.FIVE, Suit.CLUBS))]
    combo = parser.parse(_cards(a_low))
    assert combo is not None and combo.combo_type == ComboType.STRAIGHT
    assert combo.main_rank == Rank.FIVE          # A counts low → run ends at 5

    two_low = [_find_cards(r, suit=s, count=1)[0] for r, s in
               ((Rank.TWO, Suit.CLUBS), (Rank.THREE, Suit.DIAMONDS),
                (Rank.FOUR, Suit.HEARTS), (Rank.FIVE, Suit.SPADES),
                (Rank.SIX, Suit.CLUBS))]
    combo2 = parser.parse(_cards(two_low))
    assert combo2 is not None and combo2.combo_type == ComboType.STRAIGHT
    assert can_beat(combo2, combo), "2-3-4-5-6 beats A-2-3-4-5"

    a_low_pairs = []
    for r in (Rank.A, Rank.TWO, Rank.THREE):     # AA2233
        a_low_pairs.extend(_find_cards(r, count=2))
    combo3 = parser.parse(_cards(a_low_pairs))
    assert combo3 is not None and combo3.combo_type == \
        ComboType.CONSECUTIVE_PAIRS
    print("  PASS test_low_sequences_with_ace_low_and_two")


def test_sf_beats_plain_straight_and_sequences():
    """SF beats any non-bomb: plain straight (even higher), 三连对."""
    parser = ComboParser(level=2)
    sf = _sf(Suit.CLUBS, 3)  # C3-C7
    # higher plain straight 8-Q (5 cards, mixed suits → not SF)
    ids = [_find_cards(Rank(8), suit=Suit.HEARTS, count=1)[0],
           _find_cards(Rank(9), suit=Suit.DIAMONDS, count=1)[0],
           _find_cards(Rank(10), suit=Suit.CLUBS, count=1)[0],
           _find_cards(Rank(11), suit=Suit.SPADES, count=1)[0],
           _find_cards(Rank(12), suit=Suit.HEARTS, count=1)[0]]
    plain_straight = parser.parse(_cards(ids))
    assert plain_straight.combo_type == ComboType.STRAIGHT
    assert plain_straight.length == 5
    assert can_beat(sf, plain_straight)
    # 三连对 3-3-4-4-5-5 (6 cards is the only legal length now)
    cp_ids = []
    for rv in range(3, 6):
        cp_ids.extend(_find_cards(Rank(rv), count=2))
    cp = parser.parse(_cards(cp_ids))
    assert cp.combo_type == ComboType.CONSECUTIVE_PAIRS
    assert can_beat(sf, cp)
    print("  PASS test_sf_beats_plain_straight_and_sequences")


def test_straight_fixed_length_rejects_longer_runs():
    """官方规则: straights are EXACTLY 5 cards — 6/7-card runs of singles are illegal."""
    parser = ComboParser(level=2)
    # 6-card run 3-8 (mixed suits → not a 连对/钢板)
    ids = [_find_cards(Rank(rv), suit=Suit((rv - 3) % 4), count=1)[0]
           for rv in range(3, 9)]
    assert parser.parse(_cards(ids)) is None, "6-card straight must be illegal"
    # 7-card run 3-9
    ids7 = ids + [_find_cards(Rank(9), suit=Suit.HEARTS, count=1)[0]]
    assert parser.parse(_cards(ids7)) is None, "7-card straight must be illegal"
    # 8-card run 3-10 — also must not silently become anything legal
    ids8 = ids7 + [_find_cards(Rank(10), suit=Suit.DIAMONDS, count=1)[0]]
    assert parser.parse(_cards(ids8)) is None, "8-card straight must be illegal"
    print("  PASS test_straight_fixed_length_rejects_longer_runs")


def test_straight_fixed_length_finder_and_agent():
    """ComboFinder.find_all and lead candidates emit only 5-card straights."""
    # Hand spanning 3-9, MIXED suits (all-one-suit 5-windows would parse as
    # straight flush via the parser cascade). Contains overlapping 5-runs.
    suits_cycle = [Suit.CLUBS, Suit.CLUBS, Suit.CLUBS, Suit.CLUBS,
                   Suit.HEARTS, Suit.HEARTS, Suit.HEARTS]
    ids = [_find_cards(Rank(rv), suit=suits_cycle[rv - 3], count=1)[0]
           for rv in range(3, 10)]
    hand = tuple(_cards(ids))
    finder = ComboFinder(hand, level=2)
    all_combos = finder.find_all()
    straights = [c for c in all_combos if c.combo_type == ComboType.STRAIGHT]
    assert straights, "hand 3-9 (mixed suits) should contain 5-card straights"
    for c in straights:
        assert c.length == 5, f"straight must be 5 cards, got {c.length}"
    # Agent lead candidates: no non-5 straight may appear
    from guandan.ai.agent import _generate_lead_candidates
    candidates = _generate_lead_candidates(finder, hand)
    for c in candidates:
        if c.combo_type == ComboType.STRAIGHT:
            assert c.length == 5, f"lead candidate straight must be 5 cards, got {c.length}"
    print("  PASS test_straight_fixed_length_finder_and_agent")


def test_sf_vs_sf_higher_rank_wins():
    sf_3 = _sf(Suit.CLUBS, 3)   # C3-C7
    sf_5 = _sf(Suit.HEARTS, 5)  # H5-H9
    assert can_beat(sf_5, sf_3)
    assert not can_beat(sf_3, sf_5)
    print("  PASS test_sf_vs_sf_higher_rank_wins")


def test_only_rocket_and_higher_sf_beat_sf():
    parser = ComboParser(level=2)
    sf = _sf(Suit.CLUBS, 3)
    bj_all = [i for i in range(108) if _c(i).rank == Rank.BIG_JOKER]
    sj_all = [i for i in range(108) if _c(i).rank == Rank.SMALL_JOKER]
    rocket = parser.parse(_cards(bj_all + sj_all))
    assert can_beat(rocket, sf), "rocket beats SF"
    assert not can_beat(sf, rocket)
    # lower SF cannot beat higher SF
    sf_high = _sf(Suit.SPADES, 8)  # S8-S12(Q)
    sf_low = _sf(Suit.DIAMONDS, 3)
    assert not can_beat(sf_low, sf_high)
    print("  PASS test_only_rocket_and_higher_sf_beat_sf")


# ---------------------------------------------------------------------------
# Deck tests
# ---------------------------------------------------------------------------

def test_deck():
    deck = Deck.create()
    assert len(deck) == 108
    assert len(set(c.id for c in deck)) == 108  # all unique

    shuffled = Deck.shuffle(deck)
    assert len(shuffled) == 108
    # Not the same order (extremely unlikely to fail)
    assert [c.id for c in shuffled] != [c.id for c in deck]

    hands = Deck.deal(shuffled)
    assert len(hands) == 4
    assert all(len(h) == 27 for h in hands)
    # All cards distributed
    all_ids = set()
    for h in hands:
        all_ids.update(c.id for c in h)
    assert len(all_ids) == 108
    print("  PASS test_deck")


# ---------------------------------------------------------------------------
# Rules validation tests
# ---------------------------------------------------------------------------

def test_rules_leader():
    rules = RulesEngine(level=2)
    deck = Deck.shuffle(Deck.create())
    hands = Deck.deal(deck)
    table = TableState(trick_leader=0)

    # Leader plays a single: legal
    result = rules.validate_play(
        cards=[hands[0][0]],
        hand=hands[0],
        table_state=table,
        player_id=0,
        finished_positions=[],
    )
    assert result.is_legal

    # Leader passes: illegal
    result = rules.validate_play(
        cards=[],
        hand=hands[0],
        table_state=table,
        player_id=0,
        finished_positions=[],
    )
    assert not result.is_legal
    assert result.reason == PlayLegality.CANNOT_PASS_AS_LEADER
    print("  PASS test_rules_leader")


def test_rules_card_not_in_hand():
    rules = RulesEngine(level=2)
    deck = Deck.shuffle(Deck.create())
    hands = Deck.deal(deck)
    table = TableState(trick_leader=0)

    # Play a card from another player's hand
    result = rules.validate_play(
        cards=[hands[1][0]],
        hand=hands[0],
        table_state=table,
        player_id=0,
        finished_positions=[],
    )
    assert not result.is_legal
    assert result.reason == PlayLegality.CARDS_NOT_IN_HAND
    print("  PASS test_rules_card_not_in_hand")


# ---------------------------------------------------------------------------
# Scoring tests
# ---------------------------------------------------------------------------

def test_scoring():
    # Team 0: players 0,2. Team 1: players 1,3.
    # 头游=0, 二游=2 (same team) → +3
    r = calculate_result([0, 2, 1])
    assert r.winning_team == 0
    assert r.level_change == 3
    assert r.positions == [0, 2, 1, 3]

    # 头游=1, 二游=0 (diff team), 三游=3 (same as 1) → +2
    r = calculate_result([1, 0, 3])
    assert r.winning_team == 1
    assert r.level_change == 2

    # 头游=0, 二游=1 (diff), 三游=3 (diff from 0) → +1 (partner is last)
    r = calculate_result([0, 1, 3])
    assert r.winning_team == 0
    assert r.level_change == 1
    print("  PASS test_scoring")


def test_level_progression():
    assert advance_level(2, 3) == 5
    assert advance_level(13, 2) == 14  # capped at A
    assert advance_level(14, 1) == 14  # stays at A
    assert is_game_won(14) is True
    assert is_game_won(13) is False
    print("  PASS test_level_progression")


# ---------------------------------------------------------------------------
# Full game integration test
# ---------------------------------------------------------------------------

def test_full_game():
    random.seed(42)
    agents = [RandomAgent() for _ in range(4)]
    game = Game(agents, level=2)
    result = game.play_game()
    assert result.rounds_played > 0
    assert result.winning_team in (0, 1)
    assert result.final_levels[result.winning_team] >= 14
    assert len(result.round_results) == result.rounds_played
    print(f"  PASS test_full_game ({result.rounds_played} rounds)")


def test_game_no_rule_violations():
    """Run multiple games with random agents and verify no rule violations."""
    for seed in range(10):
        random.seed(seed)
        agents = [RandomAgent() for _ in range(4)]
        game = Game(agents, level=2)
        result = game.play_game()
        assert result.rounds_played > 0
        assert result.winning_team in (0, 1)
    print("  PASS test_game_no_rule_violations (10 games)")


# ---------------------------------------------------------------------------
# ComboFinder tests
# ---------------------------------------------------------------------------

def test_finder_pick_lead():
    """ComboFinder.pick_lead always returns a valid combo from a non-empty hand."""
    random.seed(42)
    deck = Deck.shuffle(Deck.create())
    hands = Deck.deal(deck)
    finder = ComboFinder(hands[0], level=2)
    for _ in range(20):
        combo = finder.pick_lead()
        assert combo is not None
        assert 1 <= combo.length <= 8
    print("  PASS test_finder_pick_lead")


# ---------------------------------------------------------------------------
# Edge case tests
# ---------------------------------------------------------------------------

def test_edge_straight_no_two():
    """A straight cannot contain rank 2 as a natural card."""
    parser = ComboParser(level=2)
    # Try: 2,3,4,5,6 — rank 2 forbidden in straight
    ids = []
    for rank in [2, 3, 4, 5, 6]:
        ids.append(_find_cards(Rank(rank), count=1)[0])
    combo = parser.parse(_cards(ids))
    assert combo is None or combo.combo_type != ComboType.STRAIGHT
    print("  PASS test_edge_straight_no_two")


def test_edge_straight_with_wild_fills_two():
    """Wild card (native rank=2 at level 2) fills a gap, is NOT treated as rank 2."""
    parser = ComboParser(level=2)
    # 3,4,wild,6,7: wild fills 5 (not treated as 2)
    ids = []
    for rank in [3, 4, 6, 7]:
        ids.append(_find_cards(Rank(rank), count=1)[0])
    h2 = [i for i in range(108) if _c(i).is_wild(2)][0]
    ids.append(h2)
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.STRAIGHT
    assert combo.main_rank == Rank.SEVEN
    print("  PASS test_edge_straight_with_wild_fills_two")


def test_straight_boundary_boundaries():
    """Fixed-5 straight boundary matrix: A-top ok, 2-bottom illegal, sequences unaffected."""
    parser = ComboParser(level=2)
    # 10-J-Q-K-A: legal (highest straight)
    ids = [_find_cards(Rank(rv), suit=Suit((rv - 10) % 4), count=1)[0]
           for rv in range(10, 15)]
    combo = parser.parse(_cards(ids))
    assert combo is not None and combo.combo_type == ComboType.STRAIGHT
    assert combo.main_rank == Rank.A and combo.length == 5
    # J-Q-K-A+2: rank 2 can never join a straight
    ids2 = [_find_cards(Rank(rv), suit=Suit((rv - 11) % 4), count=1)[0]
            for rv in range(11, 15)]
    ids2.append(_find_cards(Rank.TWO, count=1)[0])
    combo2 = parser.parse(_cards(ids2))
    assert combo2 is None or combo2.combo_type != ComboType.STRAIGHT
    # 5-card windows inside a 6-run are still individually legal (3-7, 4-8)
    six_run = [_find_cards(Rank(rv), suit=Suit((rv - 3) % 4), count=1)[0]
               for rv in range(3, 9)]
    w1 = parser.parse(_cards(six_run[:5]))
    w2 = parser.parse(_cards(six_run[1:]))
    assert w1 is not None and w1.combo_type == ComboType.STRAIGHT and w1.length == 5
    assert w2 is not None and w2.combo_type == ComboType.STRAIGHT and w2.length == 5
    # 连对/钢板 are NOT affected by the straight fix
    cp_ids = []
    for rv in range(3, 6):
        cp_ids.extend(_find_cards(Rank(rv), count=2))
    cp = parser.parse(_cards(cp_ids))
    assert cp is not None and cp.combo_type == ComboType.CONSECUTIVE_PAIRS
    steel = _find_cards(Rank(6), count=3) + _find_cards(Rank(7), count=3)
    ct = parser.parse(_cards(steel))
    assert ct is not None and ct.combo_type == ComboType.CONSECUTIVE_TRIPLES
    print("  PASS test_straight_boundary_boundaries")


def test_pick_response_to_straight_dispatches():
    """pick_response must dispatch STRAIGHT to _beat_straight (was a silent
    dispatch gap: agents could only bomb or pass on straight leads)."""
    parser = ComboParser(level=2)

    def mk(rank, suit, deck=0):
        for i in range(deck * 54, deck * 54 + 54):
            c = Card.from_id(i)
            if c.rank == rank and c.suit == suit:
                return c
        raise ValueError((rank, suit, deck))

    # table: 5-9 straight (mixed suits)
    tbl_ids = [mk(Rank.FIVE, Suit.CLUBS).id, mk(Rank.SIX, Suit.DIAMONDS, 1).id,
               mk(Rank.SEVEN, Suit.CLUBS).id, mk(Rank.EIGHT, Suit.HEARTS, 1).id,
               mk(Rank.NINE, Suit.SPADES).id]
    table_combo = parser.parse(_cards(tbl_ids))
    assert table_combo is not None and table_combo.combo_type == ComboType.STRAIGHT

    # hand with a bigger straight 10-J-Q-K-A + junk
    hand_ids = [mk(Rank.TEN, Suit.CLUBS, 1).id, mk(Rank.J, Suit.DIAMONDS).id,
                mk(Rank.Q, Suit.CLUBS, 1).id, mk(Rank.K, Suit.DIAMONDS, 1).id,
                mk(Rank.A, Suit.SPADES, 1).id, mk(Rank.THREE, Suit.CLUBS).id]
    finder = ComboFinder(_cards(hand_ids), level=2)
    resp = finder.pick_response(table_combo)
    assert resp is not None, "must find a straight response when one exists"
    assert resp.combo_type == ComboType.STRAIGHT
    assert resp.length == 5
    assert can_beat(resp, table_combo)
    print(f"  PASS pick_response STRAIGHT dispatch "
          f"({[c.display for c in resp.cards]})")


def test_pick_response_to_straight_falls_back_to_bomb():
    """No bigger straight in hand → bomb fallback (existing semantics)."""
    parser = ComboParser(level=2)

    def mk(rank, suit, deck=0):
        for i in range(deck * 54, deck * 54 + 54):
            c = Card.from_id(i)
            if c.rank == rank and c.suit == suit:
                return c
        raise ValueError((rank, suit, deck))

    tbl_ids = [mk(Rank.FIVE, Suit.CLUBS).id, mk(Rank.SIX, Suit.DIAMONDS, 1).id,
               mk(Rank.SEVEN, Suit.CLUBS).id, mk(Rank.EIGHT, Suit.HEARTS, 1).id,
               mk(Rank.NINE, Suit.SPADES).id]
    table_combo = parser.parse(_cards(tbl_ids))

    # hand WITHOUT any 5 consecutive ranks, but WITH a bomb
    bomb_ids = _find_cards(Rank.SIX, count=4)
    junk = [mk(Rank.TWO, Suit.CLUBS).id, mk(Rank.TWO, Suit.DIAMONDS, 1).id,
            mk(Rank.K, Suit.CLUBS).id]
    finder = ComboFinder(_cards(bomb_ids + junk), level=2)
    resp = finder.pick_response(table_combo)
    assert resp is not None
    assert resp.combo_type == ComboType.NORMAL_BOMB
    assert can_beat(resp, table_combo)
    print("  PASS pick_response straight→bomb fallback")


def test_edge_all_wild_pair():
    """2 wild cards form a pair at native rank (level)."""
    parser = ComboParser(level=5)
    h5_ids = [i for i in range(108) if _c(i).is_wild(5)]
    assert len(h5_ids) == 2
    combo = parser.parse(_cards(h5_ids))
    assert combo.combo_type == ComboType.PAIR
    assert combo.main_rank == Rank.FIVE
    print("  PASS test_edge_all_wild_pair")


def test_edge_wild_cannot_sub_joker():
    """Wild cards cannot substitute for jokers."""
    parser = ComboParser(level=2)
    h2 = [i for i in range(108) if _c(i).is_wild(2)][0]
    bj_all = [i for i in range(108) if _c(i).rank == Rank.BIG_JOKER]
    sj_all = [i for i in range(108) if _c(i).rank == Rank.SMALL_JOKER]

    # Wild + joker: invalid (wild can't substitute for joker)
    combo = parser.parse(_cards([h2, bj_all[0]]))
    assert combo is None, f"Wild+BJ should be invalid, got {combo}"
    combo = parser.parse(_cards([h2, sj_all[0]]))
    assert combo is None, f"Wild+SJ should be invalid, got {combo}"

    # 2 jokers of same rank: valid pair
    combo = parser.parse(_cards([bj_all[0], bj_all[1]]))
    assert combo is not None and combo.combo_type == ComboType.PAIR
    print("  PASS test_edge_wild_cannot_sub_joker")


def test_edge_triple_pair_wild():
    """Triple+Pair formed with wild cards."""
    parser = ComboParser(level=2)
    # 2 normals of rank 8 + 1 wild = triple 8
    # 2 normals of rank 3 = pair 3
    triple_ids = _find_cards(Rank.EIGHT, count=2)
    pair_ids = _find_cards(Rank.THREE, count=2)
    h2 = [i for i in range(108) if _c(i).is_wild(2)][0]
    combo = parser.parse(_cards(triple_ids + [h2] + pair_ids))
    assert combo is not None
    assert combo.combo_type in (ComboType.TRIPLE_PAIR,)
    print("  PASS test_edge_triple_pair_wild")


def test_edge_bomb_size_limit():
    """Max bomb is 8 cards (2 decks * 4 suits)."""
    parser = ComboParser(level=2)
    # 8 of a kind (all 8 copies from 2 decks)
    ids = _find_cards(Rank.THREE, count=8)
    assert len(ids) == 8
    combo = parser.parse(_cards(ids))
    assert combo.combo_type == ComboType.NORMAL_BOMB
    assert combo.length == 8
    print("  PASS test_edge_bomb_size_limit")


# ---------------------------------------------------------------------------
# Run all tests
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    print("Running Guandan core tests...\n")
if __name__ == '__main__':
    import pytest
    pytest.main([__file__, '-v'])
