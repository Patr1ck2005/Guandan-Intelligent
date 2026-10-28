"""The cooperative veto: a FILTER, not a weight.

Round 11 added `partner_exit`, a soft score bonus for not overcalling a short
partner, and it failed in exactly the way the project keeps seeing: it helped
against one bot (+0.63 levels/game, significant on paired seeds) and
significantly hurt against another (双上 0.82 -> 0.55). The diagnosis recorded
then was that a bonus competes with the tempo term, which is worth +-5..8,
while the bonus is worth a few points at most.

The published cooperation work does not do it that way: GuanZero
(arXiv:2402.13582) hand-defines cooperation as explicit gating FLAGS in the
state (cooperating = "I could trump my partner but decline"; dwarfing;
assisting). A gate cannot be outvoted by a weight, and it needs only public
information.

So this models the same rule as a candidate FILTER: when the partner is
winning the trick and is nearly out, prune every response that would
out-trump them - with the two documented exceptions:
  (a) the play empties our own hand (going out beats courtesy);
  (b) an opponent is about to finish (<=2 cards), so control matters more.

`coop_veto` is a single knob that is both the on/off switch and the partner
hand-size gate (0 = off), which keeps the hyperparameter count at one.
"""

from __future__ import annotations

from guandan.card import Card
from guandan.combo import Combo, ComboType
from guandan.table import TableState
from guandan.ai.player_view import PlayerView
from guandan.ai.agent import BlindAgent
from guandan.ai.params import AIParams

TABLE_CARD = "S5"          # seat 2 (our partner) is winning with this single


def _cards(displays):
    out = []
    for d in displays:
        for i in range(108):
            c = Card.from_id(i)
            if c.display == d and c not in out:
                out.append(c)
                break
    return tuple(out)


def _pool(n, exclude=()):
    """n distinct cards that are not in ``exclude``."""
    out = []
    for i in range(108):
        c = Card.from_id(i)
        if c.display in exclude or c in out:
            continue
        out.append(c)
        if len(out) >= n:
            break
    return tuple(out)


class _StubState:
    """Minimal GameState stand-in for a hand-built public situation."""

    def __init__(self, hands, current_player=0, last_player=2, level=2):
        self.hands = hands
        self.current_player = current_player
        self.level = level
        self.finished_positions = ()
        self.played_cards = []
        self.table = TableState()
        self.table.last_played_player = last_player
        self.table.pass_count = 0
        self.action_log = None
        self.round_over = False
        self.round_number = 1
        self.trick_number = 2

    @property
    def active_players(self):
        return [p for p in range(4) if p not in self.finished_positions]


def _view(my_hand, partner_size=2, opp_min=9):
    """Seat 0 to act; seat 2 (partner) wins the trick with a single 5.

    ``my_hand`` must be able to beat a single 5 for the situation to have any
    candidate at all (the first version of this fixture built hands that could
    not, so three tests failed on the fixture rather than on the logic).
    """
    rest = _pool(30, exclude=(TABLE_CARD,) + tuple(my_hand))
    partner = rest[:partner_size]
    opps = rest[partner_size:partner_size + opp_min]
    opp2 = rest[partner_size + opp_min:partner_size + opp_min + 6]
    hands = (_cards(my_hand), tuple(opp2), tuple(partner), tuple(opps))
    st = _StubState(hands, current_player=0, last_player=2)
    st.table.current_combo = Combo(
        combo_type=ComboType.SINGLE, cards=_cards([TABLE_CARD]),
        main_rank=_cards([TABLE_CARD])[0].rank, length=1, level=2)
    return PlayerView(st, 0)


def test_veto_is_off_by_default():
    a = BlindAgent(params=AIParams())
    assert a.choose_play(_view(("S6",))) is not None


def test_veto_passes_when_the_partner_is_short():
    """Partner on 2 cards is winning; we could beat them but must not."""
    a = BlindAgent(params=AIParams(coop_veto=4.0))
    assert a.choose_play(_view(("S6", "S7"), partner_size=2)) == []


def test_veto_does_not_apply_when_the_partner_is_long():
    a = BlindAgent(params=AIParams(coop_veto=4.0))
    assert a.choose_play(_view(("S6", "S7"), partner_size=12)), \
        "a long partner is not about to go out; normal play resumes"


def test_veto_plays_anyway_when_it_empties_our_hand():
    """Exception (a): going out ourselves beats letting the partner lead."""
    a = BlindAgent(params=AIParams(coop_veto=4.0))
    play = a.choose_play(_view(("SK",), partner_size=2))
    assert play, "must take the chance to empty our hand"


def test_veto_plays_anyway_when_an_opponent_is_about_to_finish():
    """Exception (b): with an opponent on <=2 cards, control beats courtesy."""
    a = BlindAgent(params=AIParams(coop_veto=4.0))
    play = a.choose_play(_view(("S6", "S7"), partner_size=2, opp_min=2))
    assert play, "an opponent about to finish overrides the courtesy pass"


def test_veto_needs_the_partner_to_actually_win_the_trick():
    """If an OPPONENT leads, the veto must not fire."""
    st_view = _view(("S6", "S7"), partner_size=2)
    # rebuild with an opponent as the last player
    st_view.table.last_played_player = 1
    a = BlindAgent(params=AIParams(coop_veto=4.0))
    assert a.choose_play(st_view), "no courtesy when the opponent holds the trick"
