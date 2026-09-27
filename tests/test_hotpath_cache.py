"""The hot-path caches must be transparent: same answer, less work.

MCDecider's rollout spends most of its time in four pure functions
(RESEARCH_NOTES 26). They are now memoised, and a silent caching bug would
change what the agent plays without failing any behavioural test - the golden
decision trace caught exactly such a bug during development (an id-sorted
cache key for ComboParser.parse, which resolves wild cards against the order
it is given).

These tests compare the cached path against the uncached implementation
directly, plus the two structural properties the keys depend on.
"""

from __future__ import annotations

import random

from guandan.card import Card
from guandan.combo import Combo, ComboType
from guandan.combo_finder import ComboFinder, _pick_response_cached
from guandan.combo_parser import ComboParser, _parse_key
from guandan.ai.hand_eval import estimate_rounds, _estimate_rounds_cached
from guandan.ai.agent import (_generate_lead_candidates,
                              _generate_lead_candidates_uncached)


def _hand(seed, n=27):
    rng = random.Random(seed)
    ids = rng.sample(range(108), n)
    return tuple(Card.from_id(i) for i in ids)


def test_parse_cache_matches_uncached_including_order():
    """parse() resolves wild cards against the given order, so equal card SETS
    in different orders may legitimately differ - the cache must reproduce
    each order exactly."""
    p = ComboParser(2)
    fails = 0
    for seed in range(300):
        hand = _hand(seed, 4)
        a = p.parse(list(hand))
        b = p._parse_uncached(list(hand))
        if a != b:
            fails += 1
        rev = list(reversed(hand))
        a2 = p.parse(rev)
        b2 = p._parse_uncached(rev)
        if a2 != b2:
            fails += 1
    assert fails == 0, f"{fails} parse mismatches (cache not transparent)"


def test_rounds_cache_matches_uncached():
    for seed in range(60):
        hand = _hand(seed, 20)
        assert estimate_rounds(hand, 2) == \
            _estimate_rounds_cached.__wrapped__(hand, 2)


def test_lead_candidates_cache_matches_uncached():
    for seed in range(40):
        hand = _hand(seed, 25)
        finder = ComboFinder(hand, 2)
        a = [tuple(sorted(c.id for c in x.cards))
             for x in _generate_lead_candidates(finder, hand, 13)]
        b = [tuple(sorted(c.id for c in x.cards))
             for x in _generate_lead_candidates_uncached(finder, hand, 13)]
        assert a == b, f"lead candidates differ for seed {seed}"


def test_pick_response_cache_matches_uncached():
    checked = 0
    for seed in range(60):
        hand = _hand(seed, 21)
        finder = ComboFinder(hand, 2)
        for other in range(4):
            opp = ComboFinder(_hand(seed + 500 + other, 6), 2)
            combo = opp.pick_response.__wrapped__(opp, None) \
                if False else None
            # build a plausible table combo from the opponent's own hand
            leads = _generate_lead_candidates_uncached(opp, opp.hand, 0)
            if not leads:
                continue
            table = leads[0]
            a = _pick_response_cached(hand, 2, table)
            b = finder._pick_response_uncached(table)
            assert (a is None) == (b is None), (seed, other, a, b)
            if a is not None and b is not None:
                assert sorted(c.id for c in a.cards) == \
                    sorted(c.id for c in b.cards), (seed, other)
            checked += 1
    assert checked >= 20, f"only {checked} comparisons ran"


def test_cache_keys_are_hashable_value_objects():
    """The keys rely on Card/Combo being frozen value objects: a set of cards
    in one order must not be mistaken for another order, and equal values must
    hash equally."""
    h1 = _hand(7, 8)
    h2 = tuple(Card.from_id(c.id) for c in h1)
    assert h1 == h2 and hash(h1) == hash(h2)
    assert h1 != tuple(reversed(h1))
    p = ComboParser(2)
    c = p.parse(list(h1[:1]))
    assert c is not None and hash(c) is not None
