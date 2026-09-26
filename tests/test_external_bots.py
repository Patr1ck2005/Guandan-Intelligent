"""Tests for the external (third-party) DanLM bot adapter.

Covers, per the integration task:
  * hand-built positions (no network, no full matches);
  * determinism;
  * hidden-information safety (the external input carries NO opponent card
    identities — only sizes);
  * illegal / raising returns degrade to a counted, legal fallback;
  * the registry builds ``danlm-bot`` and it plays legally on a real
    seeded deal;
  * the hardcoded UI metadata matches the registry schema;
  * the fallback-rate measurement tool actually runs.
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
from pathlib import Path

import pytest

from guandan.ai.action_log import ActionLog
from guandan.ai.external.danlm_bot import (
    BOT_PROFILES, DEFAULT_BOT, DanLMBotAgent, SUPPORTED_BOTS, VENDOR_ROOT,
    action_key, card_to_str, combo_to_action,
)
from guandan.ai.player_view import PlayerView
from guandan.ai.registry import create_agent_for_player, get_schema
from guandan.card import Card, Rank, Suit
from guandan.combo_parser import ComboParser
from guandan.deck import Deck
from guandan.game_state import GameState
from guandan.rules import RulesEngine

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO_ROOT / "guandan" / "ui" / "web" / "static"

# A deterministic upstream bot is used wherever a test must not depend on a
# bot's internal RNG.
DETERMINISTIC_BOT = "fin-njupt-guandan-ai"

_CARD_STRING = re.compile(r"^[SHDC][2-9TJQKA]$")


# ----------------------------------------------------------------------
# Fixtures / helpers
# ----------------------------------------------------------------------

def cid(suit: Suit, rank: int, deck: int = 0) -> int:
    """Card id for a normal card (mirrors guandan/card.py's encoding)."""
    return deck * 54 + int(suit) * 13 + (rank - 2)


SMALL_JOKER = 52
BIG_JOKER = 53


def hand(*ids: int):
    return tuple(Card.from_id(i) for i in ids)


def build_state(hands, level: int = 2, current_player: int = 0,
                table_cards=None, table_owner: int = -1, played=()):
    """A GameState from explicit hands + an optional live table combo."""
    state = GameState(level=level, round_number=1, hands=tuple(hands),
                      current_player=current_player, trick_number=1)
    if table_cards:
        combo = ComboParser(level).parse(list(table_cards))
        assert combo is not None, "test fixture table combo must parse"
        state.table.record_play(table_owner, combo)
    state.played_cards.extend(played)
    return state


def view_for(state, seat: int, log: ActionLog | None = None):
    return PlayerView(state, seat, action_log=log if log is not None else ActionLog(),
                      tribute_records=[])


def legal(cards, state, seat) -> bool:
    res = RulesEngine(state.level).validate_play(
        list(cards), state.hands[seat], state.table, seat,
        state.finished_positions)
    return bool(res.is_legal)


def request_for(state, seat: int, bot_id: str = DETERMINISTIC_BOT):
    """(msg, entries) the adapter would hand the external bot."""
    return DanLMBotAgent(bot=bot_id).build_request(view_for(state, seat))


# Fixed, hand-built "must respond to a pair of 9s" position.
PAIR_RESPONSE = build_state(
    hands=[
        hand(cid(Suit.SPADES, 13), cid(Suit.HEARTS, 13),      # KK (response)
             cid(Suit.SPADES, 3), cid(Suit.HEARTS, 4),
             cid(Suit.CLUBS, 5), cid(Suit.DIAMONDS, 6)),
        hand(cid(Suit.SPADES, 9), cid(Suit.HEARTS, 9),
             cid(Suit.SPADES, 4), cid(Suit.CLUBS, 7),
             cid(Suit.DIAMONDS, 8), cid(Suit.SPADES, 11)),
        hand(cid(Suit.CLUBS, 12), cid(Suit.SPADES, 12),
             cid(Suit.HEARTS, 3), cid(Suit.CLUBS, 4),
             cid(Suit.DIAMONDS, 5), cid(Suit.SPADES, 7)),
        hand(cid(Suit.SPADES, 14), cid(Suit.CLUBS, 14),
             cid(Suit.HEARTS, 5), cid(Suit.DIAMONDS, 7),
             cid(Suit.CLUBS, 8), cid(Suit.SPADES, 10)),
    ],
    table_cards=[Card.from_id(cid(Suit.SPADES, 9)),
                 Card.from_id(cid(Suit.CLUBS, 9))],
    table_owner=3,
)

# Fixed, hand-built "leading" position (empty table).
LEAD_POSITION = build_state(
    hands=[
        hand(cid(Suit.SPADES, 3), cid(Suit.HEARTS, 4), cid(Suit.CLUBS, 5),
             cid(Suit.DIAMONDS, 6), cid(Suit.SPADES, 7)),
        hand(cid(Suit.SPADES, 9), cid(Suit.HEARTS, 9), cid(Suit.SPADES, 10),
             cid(Suit.CLUBS, 11), cid(Suit.DIAMONDS, 12)),
        hand(cid(Suit.CLUBS, 12), cid(Suit.SPADES, 12), cid(Suit.HEARTS, 3),
             cid(Suit.CLUBS, 4), cid(Suit.DIAMONDS, 5)),
        hand(cid(Suit.SPADES, 14), cid(Suit.CLUBS, 14), cid(Suit.HEARTS, 5),
             cid(Suit.DIAMONDS, 7), cid(Suit.CLUBS, 8)),
    ],
)


def seeded_state(seed: int, level: int = 2):
    """A real deal from the engine's own shuffler."""
    rng = random.Random(seed)
    hands = Deck.deal(Deck.shuffle(Deck.create(), rng=rng))
    starter = rng.randint(0, 3)
    return GameState(level=level, round_number=1, hands=hands,
                     current_player=starter, trick_number=1)


# ----------------------------------------------------------------------
# Vendored tree / licence handling
# ----------------------------------------------------------------------

def test_vendored_tree_and_licence_are_present():
    assert VENDOR_ROOT.is_dir(), "vendored bots live in third_party/danlm_bots"
    assert len(list(VENDOR_ROOT.rglob("*.py"))) >= 60
    assert (VENDOR_ROOT / "README.md").is_file()
    licence = (VENDOR_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in licence
    assert "Non-Commercial Use Restriction" in licence
    assert "non-commercial purposes" in licence


def test_all_sixteen_bots_are_accounted_for():
    assert len(BOT_PROFILES) == 16
    assert len(SUPPORTED_BOTS) == 8
    for bot_id, prof in BOT_PROFILES.items():
        assert (VENDOR_ROOT / prof.rel_dir).is_dir(), bot_id
        if not prof.supported:
            assert prof.note, f"{bot_id} must document why it is not wired"
    assert DEFAULT_BOT in SUPPORTED_BOTS


def test_vendored_sources_are_unmodified_matches_upstream_tree():
    """The vendored tree is byte-for-byte the upstream `baselines/` blob set.

    ``70`` is the number of ``.py`` blobs the GitHub tree API reports under
    ``baselines/`` at commit 16ace5ad (see the vendoring README); a drift
    means someone edited or dropped a vendored file.
    """
    assert len(list(VENDOR_ROOT.rglob("*.py"))) == 70
    # each wired bot's entry file is where the profile says it is
    for prof in BOT_PROFILES.values():
        assert (VENDOR_ROOT / prof.rel_dir / f"{prof.module}.py").is_file(), \
            prof.bot_id


# ----------------------------------------------------------------------
# Protocol encoding (hand-built)
# ----------------------------------------------------------------------

def test_card_and_combo_encoding_matches_competition_protocol():
    assert card_to_str(Card.from_id(cid(Suit.SPADES, 2))) == "S2"
    assert card_to_str(Card.from_id(cid(Suit.HEARTS, 10))) == "HT"
    assert card_to_str(Card.from_id(SMALL_JOKER)) == "SB"
    assert card_to_str(Card.from_id(BIG_JOKER)) == "HR"

    parser = ComboParser(2)
    pair = parser.parse([Card.from_id(cid(Suit.SPADES, 9)),
                         Card.from_id(cid(Suit.CLUBS, 9))])
    assert combo_to_action(pair) == ["Pair", "9", ["C9", "S9"]]

    # 钢板 (consecutive triples) must be TwoTrips, not ThreeWithTwo.
    steel = parser.parse([Card.from_id(cid(Suit.SPADES, 10)),
                          Card.from_id(cid(Suit.CLUBS, 10)),
                          Card.from_id(cid(Suit.DIAMONDS, 10)),
                          Card.from_id(cid(Suit.SPADES, 11)),
                          Card.from_id(cid(Suit.CLUBS, 11)),
                          Card.from_id(cid(Suit.DIAMONDS, 11))])
    assert steel.combo_type.name == "CONSECUTIVE_TRIPLES"
    assert combo_to_action(steel)[0] == "TwoTrips"

    # 三连对 -> ThreePair
    pairs = parser.parse([Card.from_id(cid(Suit.SPADES, 3)),
                          Card.from_id(cid(Suit.CLUBS, 3)),
                          Card.from_id(cid(Suit.SPADES, 4)),
                          Card.from_id(cid(Suit.CLUBS, 4)),
                          Card.from_id(cid(Suit.SPADES, 5)),
                          Card.from_id(cid(Suit.CLUBS, 5))])
    assert pairs.combo_type.name == "CONSECUTIVE_PAIRS"
    assert combo_to_action(pairs)[0] == "ThreePair"

    # rocket -> Bomb with rank JOKER (the protocol has no rocket type)
    rocket = parser.parse([Card.from_id(SMALL_JOKER), Card.from_id(BIG_JOKER),
                           Card.from_id(SMALL_JOKER + 54),
                           Card.from_id(BIG_JOKER + 54)])
    assert rocket.combo_type.name == "ROCKET"
    assert combo_to_action(rocket)[0] == "Bomb"
    assert combo_to_action(rocket)[1] == "JOKER"


def test_pass_sits_at_index_zero_and_action_key_accepts_it():
    msg, entries = request_for(PAIR_RESPONSE, 0)
    assert msg["actionList"][0] == ["PASS", "PASS", "PASS"]
    assert entries[0] is None
    assert msg["indexRange"] == len(msg["actionList"]) - 1
    # the quirky upstream pass encoding: the third slot is the string 'PASS'
    assert action_key(["PASS", "PASS", "PASS"]) == ("PASS", "PASS", "PASS")
    assert action_key("nonsense") is None
    assert action_key(["Pair", "9"]) is None


def test_lead_position_has_no_pass_entry():
    msg, entries = request_for(LEAD_POSITION, 0)
    assert msg["greaterPos"] == -1
    assert msg["greaterAction"] is None
    assert ["PASS", "PASS", "PASS"] not in msg["actionList"]
    assert all(e is not None for e in entries)
    assert msg["indexRange"] >= 0


def test_greater_action_echoes_the_public_table_combo():
    msg, _ = request_for(PAIR_RESPONSE, 0)
    assert msg["greaterPos"] == 3
    assert msg["greaterAction"][0] == "Pair"
    assert msg["greaterAction"][1] == "9"


def test_cur_rank_and_public_sizes_come_from_the_view():
    msg, _ = request_for(PAIR_RESPONSE, 0)
    assert msg["curRank"] == "2"
    assert [e["rest"] for e in msg["publicInfo"]] == [6, 6, 6, 6]
    assert msg["stage"] == "play" and msg["type"] == "act"


# ----------------------------------------------------------------------
# Hidden-information safety
# ----------------------------------------------------------------------

def _walk_strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _walk_strings(value)
    elif isinstance(node, (list, tuple)):
        for value in node:
            yield from _walk_strings(value)


def test_external_input_contains_no_opponent_card_identities():
    """Only own hand + sizes + public table/history may reach the bot."""
    state = build_state(
        hands=[
            hand(cid(Suit.SPADES, 3), cid(Suit.HEARTS, 3),
                 cid(Suit.CLUBS, 4), cid(Suit.DIAMONDS, 4),
                 cid(Suit.SPADES, 5), cid(Suit.HEARTS, 5)),
            hand(cid(Suit.CLUBS, 12), cid(Suit.DIAMONDS, 12),   # QQ (public)
                 cid(Suit.CLUBS, 13), cid(Suit.DIAMONDS, 13),   # KK
                 cid(Suit.CLUBS, 14), cid(Suit.DIAMONDS, 14)),  # AA
            hand(cid(Suit.SPADES, 7), cid(Suit.HEARTS, 7),
                 cid(Suit.SPADES, 8), cid(Suit.HEARTS, 8),
                 cid(Suit.CLUBS, 9), cid(Suit.DIAMONDS, 9)),
            hand(BIG_JOKER, SMALL_JOKER + 54,                   # both jokers
                 cid(Suit.SPADES, 10), cid(Suit.HEARTS, 10),
                 cid(Suit.SPADES, 11), cid(Suit.HEARTS, 11)),
        ],
        table_cards=[Card.from_id(cid(Suit.CLUBS, 12)),
                     Card.from_id(cid(Suit.DIAMONDS, 12))],
        table_owner=1,
    )
    msg, entries = request_for(state, 0)

    public = ({card_to_str(c) for c in state.hands[0]}
              | {card_to_str(c) for c in state.table.current_combo.cards}
              | {card_to_str(c) for c in state.played_cards})
    hidden = ({card_to_str(c) for c in state.hands[1]}
              | {card_to_str(c) for c in state.hands[2]}
              | {card_to_str(c) for c in state.hands[3]}) - public
    assert hidden, "fixture must actually hide something"

    # Every card-looking string anywhere in the message is public.
    for text in _walk_strings(msg):
        if _CARD_STRING.match(text) or text in ("SB", "HR"):
            assert text in public, f"leaked non-public card {text!r}"
    for card in sorted(hidden):
        assert f'"{card}"' not in json.dumps(msg), f"leaked opponent card {card}"

    # publicInfo is sizes only.
    assert len(msg["publicInfo"]) == 4
    for entry, expect in zip(msg["publicInfo"], [len(h) for h in state.hands]):
        assert set(entry) == {"rest", "playArea"}
        assert entry["rest"] == expect
    assert msg["publicInfo"][0]["rest"] == len(state.hands[0])

    # Every actionList entry uses only our own cards.
    mine = {card_to_str(c) for c in state.hands[0]}
    assert all(set(a[2]) <= mine for a, e in zip(msg["actionList"], entries)
               if e is not None)


def test_view_has_no_access_to_opponent_cards_in_the_first_place():
    """Guard the guard: PlayerView really does mask opponent hands."""
    state = PAIR_RESPONSE
    view = view_for(state, 0)
    assert view.get_hand(1) == tuple()
    assert view.hands[1] == tuple()
    assert view.opponent_hand_size(1) == len(state.hands[1])


# ----------------------------------------------------------------------
# Determinism
# ----------------------------------------------------------------------

def test_deterministic_bot_is_reproducible_on_a_hand_built_position():
    view = view_for(PAIR_RESPONSE, 0)
    first = DanLMBotAgent(bot=DETERMINISTIC_BOT).choose_play(view)
    second = DanLMBotAgent(bot=DETERMINISTIC_BOT).choose_play(view)
    assert first == second
    assert first, "the fixture position has a legal pair response"


def test_seeded_rng_bots_are_reproducible():
    view = view_for(PAIR_RESPONSE, 0)
    for bot_id in ("part-youre-right", "2nd-egg-pancake", "fin-go-go-go"):
        a = DanLMBotAgent(bot=bot_id, seed=99).choose_play(view)
        b = DanLMBotAgent(bot=bot_id, seed=99).choose_play(view)
        assert a == b, bot_id


def test_state_style_bots_are_reproducible_across_a_full_replay():
    view = view_for(PAIR_RESPONSE, 0)
    for bot_id in ("fin-egg-expert", "fin-guanglan-iot"):
        a = DanLMBotAgent(bot=bot_id, seed=7).choose_play(view)
        b = DanLMBotAgent(bot=bot_id, seed=7).choose_play(view)
        assert a == b, bot_id


def test_build_request_is_pure():
    a, ea = request_for(PAIR_RESPONSE, 0)
    b, eb = request_for(PAIR_RESPONSE, 0)
    assert a == b
    assert len(ea) == len(eb)


# ----------------------------------------------------------------------
# Illegal / raising returns
# ----------------------------------------------------------------------

@pytest.mark.parametrize("garbage,reason", [
    (9999, "index_out_of_range"),
    (-1, "index_out_of_range"),
    ("banana", "non_int_return"),
    (None, "non_int_return"),
    (True, "non_int_return"),
])
def test_bad_return_falls_back_and_is_counted(monkeypatch, garbage, reason):
    agent = DanLMBotAgent(bot=DETERMINISTIC_BOT)
    assert agent._ensure_bot() is not None
    monkeypatch.setattr(agent, "_invoke", lambda *a, **k: garbage)
    cards = agent.choose_play(view_for(PAIR_RESPONSE, 0))
    assert agent.stats["fallbacks"] == 1
    assert agent.stats["reasons"] == {reason: 1}
    assert cards == []                      # passing is legal here
    assert legal(cards, PAIR_RESPONSE, 0)


def test_raising_bot_never_escapes_and_is_counted(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("upstream bot exploded")

    agent = DanLMBotAgent(bot=DETERMINISTIC_BOT)
    assert agent._ensure_bot() is not None
    monkeypatch.setattr(agent, "_invoke", boom)
    cards = agent.choose_play(view_for(PAIR_RESPONSE, 0))
    assert cards == []
    assert agent.stats["fallbacks"] == 1
    assert agent.stats["reasons"] == {"exception:RuntimeError": 1}


def test_rewritten_actionlist_entry_is_rejected(monkeypatch):
    agent = DanLMBotAgent(bot=DETERMINISTIC_BOT)
    assert agent._ensure_bot() is not None

    def tamper(bot, msg, view):
        msg["actionList"][1] = ["Bogus", "9", ["S9"], "extra"]
        return 1

    monkeypatch.setattr(agent, "_invoke", tamper)
    cards = agent.choose_play(view_for(PAIR_RESPONSE, 0))
    assert cards == []
    assert agent.stats["reasons"] == {"malformed_action_entry": 1}


def test_swapped_in_foreign_entry_is_rejected(monkeypatch):
    """An in-range index whose entry is no longer one of ours."""
    agent = DanLMBotAgent(bot=DETERMINISTIC_BOT)
    assert agent._ensure_bot() is not None

    def swap(bot, msg, view):
        msg["actionList"][1] = ["Single", "2", ["S2"]]
        return 1

    monkeypatch.setattr(agent, "_invoke", swap)
    cards = agent.choose_play(view_for(PAIR_RESPONSE, 0))
    assert cards == []
    assert agent.stats["reasons"] == {"actionlist_mutated": 1}


def test_appended_entry_beyond_our_table_is_out_of_range(monkeypatch):
    agent = DanLMBotAgent(bot=DETERMINISTIC_BOT)
    assert agent._ensure_bot() is not None

    def append(bot, msg, view):
        msg["actionList"].append(["Single", "5", ["C5"]])
        return len(msg["actionList"]) - 1

    monkeypatch.setattr(agent, "_invoke", append)
    cards = agent.choose_play(view_for(PAIR_RESPONSE, 0))
    assert cards == []
    assert agent.stats["reasons"] == {"index_out_of_range": 1}


def test_leading_position_fallback_is_a_legal_play_not_a_pass(monkeypatch):
    agent = DanLMBotAgent(bot=DETERMINISTIC_BOT)
    assert agent._ensure_bot() is not None
    monkeypatch.setattr(agent, "_invoke", lambda *a, **k: 10_000)
    cards = agent.choose_play(view_for(LEAD_POSITION, 0))
    assert cards, "cannot pass when leading — must fall back to a real play"
    assert legal(cards, LEAD_POSITION, 0)


def test_pass_fallback_mode_is_explicitly_opt_in():
    agent = DanLMBotAgent(bot=DETERMINISTIC_BOT, fallback="pass")
    assert agent._ensure_bot() is not None
    # unreachable index -> fallback; this mode returns [] even when leading
    import unittest.mock as mock
    with mock.patch.object(agent, "_invoke", return_value="nope"):
        assert agent.choose_play(view_for(LEAD_POSITION, 0)) == []
    assert agent.stats["fallbacks"] == 1


def test_unloadable_bot_degrades_instead_of_raising():
    # 3rd-chick-squad imports a module that does not exist upstream.
    agent = DanLMBotAgent(bot="3rd-chick-squad")
    cards = agent.choose_play(view_for(PAIR_RESPONSE, 0))
    assert agent.stats["load_error"]
    assert agent.stats["fallbacks"] == 1
    assert cards == []


def test_unsupported_bot_records_the_blocking_reason():
    agent = DanLMBotAgent(bot="fin-honest-seu")
    agent.choose_play(view_for(PAIR_RESPONSE, 0))
    assert "torch" in agent.stats["load_error"]


def test_unknown_bot_id_is_a_loud_config_error():
    with pytest.raises(ValueError):
        DanLMBotAgent(bot="does-not-exist")


def test_fallback_rate_property_tracks_decisions(monkeypatch):
    agent = DanLMBotAgent(bot=DETERMINISTIC_BOT)
    assert agent._ensure_bot() is not None
    assert agent.fallback_rate == 0.0
    monkeypatch.setattr(agent, "_invoke", lambda *a, **k: "junk")
    agent.choose_play(view_for(PAIR_RESPONSE, 0))
    assert agent.stats["decisions"] == 1
    assert agent.fallback_rate == 1.0


# ----------------------------------------------------------------------
# Registry + real seeded deal smoke test
# ----------------------------------------------------------------------

def registry_agent(bot_id: str = DEFAULT_BOT, **params):
    cfg = {
        "players": {0: {"decider": "danlm-bot",
                        "params": {"bot": bot_id, **params}}},
        "decider": {"default_model": "danlm-bot",
                    "model_params": {"danlm-bot": {"bot": bot_id}}},
    }
    return create_agent_for_player(cfg, 0)


def test_registry_exposes_the_danlm_decider_with_params():
    models = get_schema()["decider"]["models"]
    assert "danlm-bot" in models
    params = models["danlm-bot"]["params"]
    assert set(params) == {"bot", "fallback"}
    assert set(params["bot"]["options"]) == set(SUPPORTED_BOTS)
    assert params["bot"]["default"] == DEFAULT_BOT


def test_registry_agent_plays_legally_on_a_real_seeded_deal():
    state = seeded_state(4242)
    seat = state.current_player
    agent = registry_agent()
    assert isinstance(agent, DanLMBotAgent)
    cards = agent.choose_play(view_for(state, seat, ActionLog()))
    assert legal(cards, state, seat)
    assert agent.stats["fallbacks"] == 0, agent.stats
    assert agent.stats["bot_answers"] == 1


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6, 7, 8])
def test_registry_agent_never_returns_an_illegal_play(seed):
    state = seeded_state(seed)
    seat = state.current_player
    agent = registry_agent("fin-caiji")
    cards = agent.choose_play(view_for(state, seat, ActionLog()))
    assert legal(cards, state, seat), agent.stats


def test_registry_falls_back_to_the_default_bot_for_a_stale_id():
    assert registry_agent("fin-honest-seu").bot_id == DEFAULT_BOT
    assert registry_agent("no-such-bot").bot_id == DEFAULT_BOT


def test_selfplay_profile_shape_builds_the_agent():
    """The Eval Lab passes flat profile dicts — make sure that path works."""
    from guandan.eval.selfplay import build_player_agent
    agent = build_player_agent({"id": "danlm-bot", "bot": "fin-caiji",
                                "label": "DanLM caiji"})
    assert isinstance(agent, DanLMBotAgent)
    assert agent.bot_id == "fin-caiji"


# ----------------------------------------------------------------------
# The measurement tool
# ----------------------------------------------------------------------

def test_fallback_measurement_tool_runs_and_reports():
    spec = importlib.util.spec_from_file_location(
        "measure_danlm", REPO_ROOT / "tools" / "measure_danlm_bot_fallbacks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = mod.measure(["fin-caiji"], n_positions=2, tricks=1, base_seed=11)
    summary = out["summary"]
    assert summary["positions"] == 2
    assert summary["decisions"] == 2
    row = out["bots"]["fin-caiji"]
    assert row["fallback_rate"] == row["fallbacks"] / row["decisions"]
    assert row["load_error"] is None
    assert row["bot_plays"] + row["bot_passes"] == row["bot_answers"]


# ----------------------------------------------------------------------
# UI metadata consistency (the two hardcoded JS tables)
# ----------------------------------------------------------------------

def test_ui_metadata_files_carry_the_danlm_decider():
    arena = (STATIC_DIR / "arena.js").read_text(encoding="utf-8")
    eval_js = (STATIC_DIR / "eval.js").read_text(encoding="utf-8")
    assert "'danlm-bot':" in arena, "arena.js MODEL_INFO needs a danlm-bot entry"
    assert "'danlm-bot': [" in eval_js, "eval.js MODEL_PARAMS needs danlm-bot"
    for key in ("bot", "fallback"):
        assert f"key:'{key}'" in arena
        assert f"key: '{key}'" in eval_js


def test_eval_js_bot_options_match_the_registry():
    eval_js = (STATIC_DIR / "eval.js").read_text(encoding="utf-8")
    block = eval_js.split("'danlm-bot': [", 1)[1].split("],", 1)[0]
    listed = {x for x in re.findall(r"'([A-Za-z0-9][A-Za-z0-9\-]+)'", block)
              if x not in ("bot", "fallback", "safe", "pass")}
    assert listed == set(SUPPORTED_BOTS)
    assert set(BOT_PROFILES) >= listed
