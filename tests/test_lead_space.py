"""The lead-space knob: how much of the legal lead space we even propose.

Section 19 measured that `_generate_lead_candidates` - the ONLY source of
leads for every model in the project - offers the five lowest singles, five
lowest pairs, three triples and a single straight family. In an early-game
hand that is 9.9 of 34.2 legal leads (29% coverage), and in 6.7% of sampled
positions a lead outside that list was a full level better by the external
yardstick. Unlike the cooperative rules (which touch ~2% of decisions), this
applies to EVERY lead decision, so it is worth a knob and a panel test.

`lead_space` = 0 keeps the historic table exactly; a positive value raises the
caps (13 = every distinct rank can be led as a single) and allows more than
one straight family.
"""

from __future__ import annotations

from guandan.deck import Deck
from guandan.combo_finder import ComboFinder
from guandan.ai.agent import _generate_lead_candidates
from guandan.ai.unified_scorer import Weights


def _hand(seed=11):
    import random
    rng = random.Random(seed)
    return tuple(Deck.deal(Deck.shuffle(Deck.create(), rng=rng))[0])


def test_default_keeps_the_historic_table():
    hand = _hand()
    f = ComboFinder(hand, 2)
    assert ([c.length for c in _generate_lead_candidates(f, hand)]
            == [c.length for c in _generate_lead_candidates(f, hand, 0)])


def test_wider_space_proposes_more_leads():
    hand = _hand()
    f = ComboFinder(hand, 2)
    narrow = _generate_lead_candidates(f, hand, 0)
    wide = _generate_lead_candidates(f, hand, 13)
    assert len(wide) > len(narrow), (len(narrow), len(wide))


def test_wider_space_includes_high_singles_that_narrow_cannot_offer():
    hand = _hand()
    f = ComboFinder(hand, 2)
    narrow = {(c.combo_type, c.main_rank, c.length)
              for c in _generate_lead_candidates(f, hand, 0)}
    wide = {(c.combo_type, c.main_rank, c.length)
            for c in _generate_lead_candidates(f, hand, 13)}
    added = wide - narrow
    assert added, "the wider space must add options"
    # at least one added option is a single, i.e. a rank we could not lead
    assert any(k[0].name == "SINGLE" for k in added)


def test_weights_carry_the_knob_and_default_off():
    assert Weights().lead_space == 0
    assert Weights(lead_space=13).lead_space == 13


def test_every_proposed_lead_is_legal():
    """Widening must not invent illegal combos."""
    from guandan.rules import RulesEngine
    from guandan.game_state import GameState
    from guandan.table import TableState
    hand = _hand(23)
    f = ComboFinder(hand, 2)
    st = GameState(level=2, round_number=1,
                   hands=(hand, (), (), ()), current_player=0, trick_number=1)
    st.table = TableState()
    rules = RulesEngine(2)
    for c in _generate_lead_candidates(f, hand, 13):
        res = rules.validate_play(cards=list(c.cards), hand=hand,
                                  table_state=st.table, player_id=0,
                                  finished_positions=())
        assert res.is_legal, (c, getattr(res, "reason", None))
