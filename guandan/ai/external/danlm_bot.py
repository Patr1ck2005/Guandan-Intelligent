"""Adapter: DanLM's vendored competition bots as Guandan agents.

Why this file exists
--------------------
DanLM (https://github.com/dashidhy/DanLM) ships ``baselines/`` — 16 pure
Python bots from the 1st National GuanDan AI Algorithm Competition, which
DanLM re-published "bug fixed one by one". Their *engine* is macOS-ARM64
only (``*.cpython-312-darwin.so``), so this adapter does **not** run any
DanLM code path: it speaks the competition's own JSON action protocol
(``actionList`` / ``indexRange`` / ``handCards`` / ``greaterPos`` ...),
which the bot sources parse themselves, and which we rebuild from our
``PlayerView``.

Protocol reconstruction
-----------------------
The message shape is not documented in one place upstream; it was
recovered from the bots' own readers (and the competition template's
``state.py`` docstrings that DanLM vendored alongside them):

* ``actionList`` is a list of ``[type, rank, [card, ...]]`` triples;
  a pass is the literal ``['PASS', 'PASS', 'PASS']`` and — a convention
  several bots depend on (``1st-lalala`` iterates ``actionList[1:]``,
  ``fin-xishang-tech`` tests ``actionList[0]`` for PASS) — sits at index 0
  whenever passing is legal.
* ``type`` ∈ Single / Pair / Trips / ThreeWithTwo / ThreePair(三连对) /
  TwoTrips(钢板) / Straight / StraightFlush / Bomb. There is no separate
  rocket type: a rocket is ``Bomb`` with rank ``JOKER``.
* ``rank`` is the combo's comparison rank as a character: ``2``-``9``,
  ``T``, ``J``, ``Q``, ``K``, ``A``, ``B`` (small joker), ``R`` (big joker).
* cards are ``<suit><rank>``: suits ``S/H/C/D``; jokers are ``SB`` and
  ``HR`` (evidence: ``1st-lalala/utils.py`` maps index 13 of suit ``S`` to
  ``B`` and of suit ``H`` to ``R``; ``2nd-no-ai/config.py`` uses
  ``cardRanks=['2'..'A','B','R']``).
* the bot returns an **index** into ``actionList``, not cards.

The bot therefore only ever picks from the candidate set *we* build with
our own enumerator and validator, and we map its answer back through the
same table — so a single index can never silently become a different play
without being counted (see ``DanLMBotAgent.stats``).

Hidden information
------------------
Only ``view.my_hand``, public table state, the public action log, hand
*sizes* and tribute records go into the message. Opponent card identities
are never touched — see ``tests/test_external_bots.py``.

Licence
-------
The vendored sources are Apache-2.0 **with an added non-commercial
restriction (Section 10)**; see ``third_party/danlm_bots/LICENSE`` and the
README there. They are vendored unmodified, for non-commercial evaluation.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ...card import Card, Rank, Suit
from ...combo import Combo, ComboType
from ...rules import RulesEngine
from ..agent import BaseAgent

# guandan/ai/external/danlm_bot.py -> project root
VENDOR_ROOT = Path(__file__).resolve().parents[3] / "third_party" / "danlm_bots"


# ==================================================================
# Card / combo <-> competition protocol encoding
# ==================================================================

_RANK_CHAR: Dict[Rank, str] = {
    Rank.TWO: "2", Rank.THREE: "3", Rank.FOUR: "4", Rank.FIVE: "5",
    Rank.SIX: "6", Rank.SEVEN: "7", Rank.EIGHT: "8", Rank.NINE: "9",
    Rank.TEN: "T", Rank.J: "J", Rank.Q: "Q", Rank.K: "K", Rank.A: "A",
    Rank.SMALL_JOKER: "B", Rank.BIG_JOKER: "R",
}

_SUIT_CHAR: Dict[Suit, str] = {
    Suit.CLUBS: "C", Suit.DIAMONDS: "D", Suit.HEARTS: "H", Suit.SPADES: "S",
}

# Competition type names. Note the upstream naming: ThreePair is 三连对
# (3+ consecutive pairs), TwoTrips is 钢板 (2+ consecutive triples) — NOT
# triple+pair, which is ThreeWithTwo. Getting this wrong would silently
# hand every bot nonsense actions.
_TYPE_NAME: Dict[ComboType, str] = {
    ComboType.SINGLE: "Single",
    ComboType.PAIR: "Pair",
    ComboType.TRIPLE: "Trips",
    ComboType.TRIPLE_PAIR: "ThreeWithTwo",
    ComboType.STRAIGHT: "Straight",
    ComboType.CONSECUTIVE_PAIRS: "ThreePair",
    ComboType.CONSECUTIVE_TRIPLES: "TwoTrips",
    ComboType.NORMAL_BOMB: "Bomb",
    ComboType.STRAIGHT_FLUSH: "StraightFlush",
    ComboType.ROCKET: "Bomb",          # rocket == Bomb with rank JOKER
}

PASS_ACTION: Tuple[str, str, Tuple[str, ...]] = ("PASS", "PASS", "PASS")


def card_to_str(card: Card) -> str:
    """Our Card -> competition card string ('S2', 'HT', 'SB', 'HR')."""
    if card.rank == Rank.SMALL_JOKER:
        return "SB"
    if card.rank == Rank.BIG_JOKER:
        return "HR"
    return f"{_SUIT_CHAR[card.suit]}{_RANK_CHAR[card.rank]}"


def combo_to_action(combo: Combo) -> List[Any]:
    """Our Combo -> competition actionList triple [type, rank, [cards]]."""
    cards = [card_to_str(c) for c in _sorted_cards(combo.cards)]
    if combo.combo_type == ComboType.ROCKET:
        return ["Bomb", "JOKER", cards]
    return [_TYPE_NAME[combo.combo_type],
            _RANK_CHAR[combo.main_rank],
            cards]


def _sorted_cards(cards: Sequence[Card]) -> List[Card]:
    return sorted(cards, key=lambda c: (c.rank.value, c.suit.value, c.id))


def action_key(action: Any) -> Optional[Tuple[str, str, Tuple[str, ...]]]:
    """Normalize a bot-visible action triple into a hashable key.

    Returns None when the value does not have the expected triple shape —
    a mutated or replaced entry must not be silently accepted. Note the
    pass entry is the literal ``['PASS', 'PASS', 'PASS']``: its third slot
    is the *string* ``'PASS'``, not a card list (upstream bots test
    ``action[2] != "PASS"``), so it gets its own case.
    """
    if isinstance(action, (list, tuple)) and tuple(action) == PASS_ACTION:
        return PASS_ACTION
    if not isinstance(action, (list, tuple)) or len(action) != 3:
        return None
    type_, rank, cards = action
    if not isinstance(type_, str) or not isinstance(rank, str):
        return None
    if not isinstance(cards, (list, tuple)):
        return None
    if not all(isinstance(c, str) for c in cards):
        return None
    return (type_, rank, tuple(cards))


# ==================================================================
# Bot profiles
# ==================================================================

@dataclass(frozen=True)
class BotProfile:
    """How to load and drive one vendored bot.

    ``call`` selects the entry signature; the upstream bots disagree on it
    (they were written against the competition harness, whose adapter is a
    compiled .so we cannot read), so each profile states its signature
    explicitly instead of guessing at call time.
    """

    bot_id: str
    rel_dir: str
    module: str = "action"
    cls: str = "Action"
    method: str = "parse"
    call: str = "msg"
    ctor: str = "none"           # none | name | logfile
    state_module: Optional[str] = None
    state_cls: Optional[str] = None
    supported: bool = True
    note: str = ""


_DEFAULT_CTOR_ARG = {
    "none": None,
    "name": "danlm-bot",
    "logfile": "",
}

_PROFILES: Tuple[BotProfile, ...] = (
    BotProfile(
        "fin-njupt-guandan-ai", "fin-njupt-guandan-ai",
        ctor="name", call="msg_pos_rest",
        note="deterministic scoring bot; strongest baseline per DanLM README",
    ),
    BotProfile(
        "fin-xishang-tech", "fin-xishang-tech/锡商科技",
        call="msg_pos",
        note="deterministic team/first/enemy split by public info",
    ),
    BotProfile(
        "fin-caiji", "fin-caiji/caiji",
        module="action", cls="Action", call="msg",
        note="deterministic rank-structure scorer (strong_rule.Action)",
    ),
    BotProfile(
        "fin-go-go-go", "fin-go-go-go/冲冲冲",
        call="msg",
        note="deterministic hand-shape heuristics (uses no RNG despite the name)",
    ),
    BotProfile(
        "part-youre-right", "part-youre-right/你说的都对",
        module="AIAction_back", cls="AIAction", call="msg_rest_rounds_pos",
        note="RNG fallbacks (seedable via `seed` param); its second "
             "argument is the round counter — we pass the round number, "
             "the closest public analogue of the upstream episode index",
    ),
    BotProfile(
        "2nd-egg-pancake", "2nd-egg-pancake",
        cls="Action", method="parse_AI", call="msg_ai_pos",
        note="large rule base; falls back to randint when it has no opinion",
    ),
    BotProfile(
        "fin-egg-expert", "fin-egg-expert/吃蛋能手",
        module="my_action", cls="MyAction", ctor="logfile", call="msg_state",
        state_module="state", state_cls="State",
        note="driven through its own State object (public action replay)",
    ),
    BotProfile(
        "fin-guanglan-iot", "fin-guanglan-iot/光蓝物联",
        module="my_action", cls="MyAction", ctor="logfile", call="msg_state",
        state_module="state", state_cls="State",
        note="driven through its own State object (public action replay)",
    ),
    # ---- vendored but not wired (exact blocking reason, see note) ----
    BotProfile(
        "1st-lalala", "1st-lalala", supported=False,
        call="rule_parse",
        note="entry `rule_parse(msg, mypos, remaincards, history, "
             "remain_cards_classbynum, pass_num, my_pass_num, tribute_result)` "
             "needs the competition harness's per-seat history / remaining-card "
             "bookkeeping, which PlayerView does not reproduce faithfully — "
             "refusing to fake it",
    ),
    BotProfile(
        "2nd-flush-bomb", "2nd-flush-bomb", supported=False,
        call="rule_parse",
        note="same `rule_parse` harness signature as 1st-lalala",
    ),
    BotProfile(
        "3rd-hulalala", "3rd-hulalala/new_version", supported=False,
        call="rule_parse",
        note="same `rule_parse` harness signature as 1st-lalala",
    ),
    BotProfile(
        "2nd-no-ai", "2nd-no-ai", supported=False, call="msg",
        note="its shipped entry point IS `return randint(0, indexRange)` — a "
             "random baseline, not a strategy",
    ),
    BotProfile(
        "3rd-chick-squad", "3rd-chick-squad/幺鸡小分队", supported=False,
        call="msg_pos",
        note="`from test import tsolve` — that module is absent from the "
             "upstream repository, so the bot cannot be imported at all",
    ),
    BotProfile(
        "3rd-ez", "3rd-ez", supported=False, call="msg",
        note="`action.py` opens `data1.txt` in the process CWD (its own "
             "state.py writes it); not wired to avoid CWD side effects",
    ),
    BotProfile(
        "part-369", "part-369/369", supported=False, call="msg",
        note="same CWD `data1.txt` dependency as 3rd-ez",
    ),
    BotProfile(
        "fin-honest-seu", "fin-honest-seu/东大老实人", supported=False,
        call="state", 
        note="`import torch` (and a 240 KB pickled model) — torch is not "
             "installed and is out of scope",
    ),
)

BOT_PROFILES: Dict[str, BotProfile] = {p.bot_id: p for p in _PROFILES}
SUPPORTED_BOTS: Tuple[str, ...] = tuple(
    p.bot_id for p in _PROFILES if p.supported)
DEFAULT_BOT: str = "fin-njupt-guandan-ai"


def describe_bots() -> List[dict]:
    """Machine-readable profile table (used by tools and the UI metadata)."""
    return [
        {"id": p.bot_id, "supported": p.supported, "call": p.call,
         "note": p.note}
        for p in _PROFILES
    ]


# ==================================================================
# Isolated import of a vendored bot
# ==================================================================

_IMPORT_LOCK = threading.RLock()


class _BotUnavailable(RuntimeError):
    """Raised internally when a bot could not be loaded/imported."""


def _sibling_names(bot_dir: Path) -> set:
    names = set()
    for entry in bot_dir.iterdir():
        if entry.is_file() and entry.suffix == ".py":
            names.add(entry.stem)
        elif entry.is_dir() and (entry / "__init__.py").exists():
            names.add(entry.name)
    return names


@contextlib.contextmanager
def _isolated_sys_path(bot_dir: Path):
    """Load sibling modules from ``bot_dir`` without leaking them.

    Every bot ships ``action.py`` / ``state.py`` / ``utils.py`` under the
    same top-level names, so a plain ``sys.path`` import would have bots
    steal each other's modules. We shadow (and restore) the affected
    ``sys.modules`` entries for the duration of the import; the bots use
    ``from X import Y``, so the bound references stay valid afterwards.
    """
    names = _sibling_names(bot_dir)
    with _IMPORT_LOCK:
        saved = {}
        for name in list(sys.modules):
            if name.split(".")[0] in names:
                saved[name] = sys.modules.pop(name)
        sys.path.insert(0, str(bot_dir))
        try:
            yield
        finally:
            try:
                sys.path.remove(str(bot_dir))
            except ValueError:
                pass
            for name in list(sys.modules):
                if name.split(".")[0] in names:
                    del sys.modules[name]
            sys.modules.update(saved)


def _load_bot(profile: BotProfile) -> Tuple[Any, Any]:
    """Import the bot module and return (entry_instance, state_instance)."""
    bot_dir = VENDOR_ROOT / profile.rel_dir
    if not (bot_dir / f"{profile.module}.py").exists():
        raise _BotUnavailable(
            f"vendored file missing: {bot_dir / (profile.module + '.py')}")

    with _isolated_sys_path(bot_dir):
        try:
            module = importlib.import_module(profile.module)
        except Exception as exc:                      # noqa: BLE001
            raise _BotUnavailable(
                f"import {profile.module} failed: {type(exc).__name__}: {exc}"
            ) from exc
        entry_cls = getattr(module, profile.cls, None)
        if entry_cls is None:
            raise _BotUnavailable(
                f"{profile.module}.{profile.cls} not found")

        ctor_arg = _DEFAULT_CTOR_ARG[profile.ctor]
        try:
            entry = entry_cls() if profile.ctor == "none" else entry_cls(ctor_arg)
        except Exception as exc:                      # noqa: BLE001
            raise _BotUnavailable(
                f"{profile.cls}(...) failed: {type(exc).__name__}: {exc}"
            ) from exc

        state = None
        if profile.state_module:
            try:
                state_mod = importlib.import_module(profile.state_module)
                state_cls = getattr(state_mod, profile.state_cls)
                state = (state_cls(ctor_arg) if profile.ctor != "none"
                         else state_cls())
            except Exception as exc:                  # noqa: BLE001
                raise _BotUnavailable(
                    f"state {profile.state_module}.{profile.state_cls} failed: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
    return entry, state


# ==================================================================
# The adapter agent
# ==================================================================

class DanLMBotAgent(BaseAgent):
    """Drive one vendored DanLM competition bot as our ``BaseAgent``.

    Contract:
      * ``choose_play(view) -> List[Card]`` (``[]`` = pass), exactly like
        every other agent;
      * never raises into gameplay — load errors, bot exceptions,
        out-of-range indices, rewritten ``actionList`` entries and any
        move our own ``RulesEngine`` rejects all degrade to a safe legal
        play (pass when passing is legal, otherwise the lowest single);
      * every degradation increments a counter in ``self.stats``, so the
        mismatch rate is measurable instead of hidden.
    """

    name = "DanLM 外部规则 Bot"
    description = ("DanLM 仓库 vendored 竞赛规则型 bot（纯 Python 源码，"
                   "进程内适配器；外部对手，不参与本引擎内部的算法对比）")

    def __init__(self, bot: str = DEFAULT_BOT, fallback: str = "safe",
                 seed: Optional[int] = None, **_ignored):
        if bot not in BOT_PROFILES:
            raise ValueError(
                f"unknown DanLM bot {bot!r} (available: {sorted(BOT_PROFILES)})")
        self.bot_id = bot
        self.profile = BOT_PROFILES[bot]
        self.fallback_mode = fallback if fallback in ("safe", "pass") else "safe"
        self.seed = seed

        self._bot = None
        self._state = None
        self._load_error: Optional[str] = None
        self._replayed = 0          # action-log entries already replayed

        self.stats: Dict[str, Any] = {
            "bot": bot,
            "decisions": 0,
            "bot_answers": 0,        # bot returned something we mapped & accepted
            "fallbacks": 0,
            "reasons": {},           # reason -> count
            "load_error": None,
        }

    # ------------------------------------------------------------------
    # Introspection helpers (used by tools/tests)
    # ------------------------------------------------------------------

    @property
    def fallback_rate(self) -> float:
        n = self.stats["decisions"]
        return (self.stats["fallbacks"] / n) if n else 0.0

    def _count(self, reason: str) -> None:
        self.stats["reasons"][reason] = self.stats["reasons"].get(reason, 0) + 1

    # ------------------------------------------------------------------
    # Lazy, defensive load
    # ------------------------------------------------------------------

    def _ensure_bot(self):
        if self._bot is None and self._load_error is None:
            if not self.profile.supported:
                self._load_error = f"unsupported: {self.profile.note}"
            else:
                try:
                    self._bot, self._state = _load_bot(self.profile)
                except _BotUnavailable as exc:
                    self._load_error = str(exc)
                except Exception as exc:              # noqa: BLE001
                    self._load_error = f"{type(exc).__name__}: {exc}"
            self.stats["load_error"] = self._load_error
        return self._bot

    # ------------------------------------------------------------------
    # Request construction (public hand + public info only)
    # ------------------------------------------------------------------

    def _enumerate(self, view) -> List[Combo]:
        """Legal candidates for this decision, from OUR engine only."""
        from ..candidate_enum import create_enumerator
        table = view.table
        is_lead = table.is_empty or table.last_played_player == view.player_id
        combos = create_enumerator("full").enumerate(
            view.my_hand, view, is_lead,
            None if is_lead else table.current_combo, view.level)
        out: List[Combo] = []
        seen = set()
        for combo in combos:
            key = tuple(sorted(c.id for c in combo.cards))
            if key in seen:
                continue
            seen.add(key)
            out.append(combo)
        out.sort(key=lambda c: (c.combo_type.value, c.main_rank.value,
                                c.length, tuple(sorted(x.id for x in c.cards))))
        return out

    def build_request(self, view) -> Tuple[dict, List[Optional[Combo]]]:
        """Build the competition-protocol message for ``view``.

        Returns ``(msg, entries)`` where ``entries[i]`` is the ``Combo``
        the i-th ``actionList`` entry means (``None`` = pass). No opponent
        card identity ever enters ``msg``.
        """
        table = view.table
        is_lead = table.is_empty or table.last_played_player == view.player_id
        combos = self._enumerate(view)

        action_list: List[List[Any]] = []
        entries: List[Optional[Combo]] = []
        if not is_lead:
            # PASS first: several bots index actionList[0] to detect it.
            action_list.append(list(PASS_ACTION))
            entries.append(None)
        for combo in combos:
            action_list.append(combo_to_action(combo))
            entries.append(combo)

        sizes = [len(view.my_hand) if p == view.player_id
                 else view.opponent_hand_size(p) for p in range(4)]

        greater_pos = -1 if is_lead else table.last_played_player
        greater_action = (combo_to_action(table.current_combo)
                          if not is_lead and table.current_combo else None)

        level_char = _RANK_CHAR[Rank(view.level)]
        msg = {
            "type": "act",
            "stage": "play",
            "myPos": view.player_id,
            "handCards": [card_to_str(c) for c in _sorted_cards(view.my_hand)],
            "actionList": action_list,
            "indexRange": len(action_list) - 1,
            "curRank": level_char,
            "curPos": view.player_id,
            "curAction": None,
            "greaterPos": greater_pos,
            "greaterAction": greater_action,
            # sizes only — never the cards behind them
            "publicInfo": [{"rest": n, "playArea": []} for n in sizes],
            # Team levels are whole-game state that PlayerView deliberately
            # does not expose; the round level is the only public proxy.
            "selfRank": level_char,
            "oppoRank": level_char,
            "antiNum": 0,
            "antiPos": [],
            "result": _tribute_result(view),
        }
        return msg, entries

    # ------------------------------------------------------------------
    # Bot invocation
    # ------------------------------------------------------------------

    def _replay_public_history(self, state, view) -> None:
        """Feed a bot's own State object the public action history once."""
        log = getattr(view, "action_log", None)
        if log is None:
            return
        actions = log.actions
        if self._replayed == 0:
            state.parse({
                "type": "notify", "stage": "beginning",
                "handCards": [card_to_str(c) for c in _sorted_cards(view.my_hand)],
                "myPos": view.player_id,
            })
        greater_pos, greater_action, trick = -1, None, None
        for action in actions[self._replayed:]:
            if action.trick_id != trick:
                trick, greater_pos, greater_action = action.trick_id, -1, None
            if action.type == "play" and action.combo is not None:
                triple = combo_to_action(action.combo)
                greater_pos, greater_action = action.player, triple
            else:
                triple = list(PASS_ACTION)
            state.parse({
                "type": "notify", "stage": "play",
                "curPos": action.player,
                "curAction": triple,
                "greaterPos": greater_pos,
                "greaterAction": greater_action,
            })
        self._replayed = len(actions)

    def _invoke(self, bot, msg: dict, view) -> Any:
        """Call the bot's entry point; stdout is swallowed (they print a lot)."""
        prof = self.profile
        sizes = [len(view.my_hand) if p == view.player_id
                 else view.opponent_hand_size(p) for p in range(4)]
        method = getattr(bot, prof.method)
        if prof.call == "msg":
            return method(msg)
        if prof.call == "msg_pos":
            return method(msg, view.player_id)
        if prof.call == "msg_pos_rest":
            return method(msg, view.player_id, sizes)
        if prof.call == "msg_ai_pos":
            return method(msg, view.player_id)
        if prof.call == "msg_rest_rounds_pos":
            return method(msg, sizes, view.round_number, view.player_id)
        if prof.call == "msg_state":
            self._replay_public_history(self._state, view)
            self._state.parse(msg)      # rebuilds its ordered-card view
            return method(msg, self._state)
        raise _BotUnavailable(f"unknown call style {prof.call!r}")

    # ------------------------------------------------------------------
    # Answer resolution
    # ------------------------------------------------------------------

    def _safe_play(self, view, combos: Sequence[Combo]) -> List[Card]:
        """A legal play when we cannot pass — never an exception."""
        table = view.table
        can_pass = (not table.is_empty
                    and table.last_played_player != view.player_id)
        if self.fallback_mode == "safe" and not can_pass:
            if combos:
                return list(combos[0].cards)
            hand = view.my_hand
            if hand:
                # a single is always a legal lead
                return [min(hand, key=lambda c: (c.rank.value, c.suit.value, c.id))]
        return []

    def _resolve(self, raw: Any, action_list: List[List[Any]],
                 entries: Sequence[Optional[Combo]], view) -> Optional[List[Card]]:
        """Map the bot's index back to cards. None => fallback needed."""
        if isinstance(raw, bool) or not isinstance(raw, int):
            self._count("non_int_return")
            return None
        if raw < 0 or raw >= len(action_list) or raw >= len(entries):
            self._count("index_out_of_range")
            return None

        visible = action_list[raw]
        key = action_key(visible)
        if key is None:
            self._count("malformed_action_entry")
            return None
        # The bot may have rewritten the list it received; accept the answer
        # only if what it points at is still exactly one of our entries.
        combo = _lookup_entry(entries, key)
        if combo is _MISS:
            self._count("actionlist_mutated")
            return None
        if combo is None:                      # the PASS entry
            return []
        return list(combo.cards)

    def _validate(self, cards: List[Card], view) -> bool:
        """Our own rules are the final gate."""
        if not cards:
            table = view.table
            return (not table.is_empty
                    and table.last_played_player != view.player_id)
        engine = RulesEngine(view.level)
        result = engine.validate_play(
            list(cards), view.my_hand, view.table,
            view.player_id, view.finished_positions)
        return bool(result.is_legal)

    # ------------------------------------------------------------------
    # Agent interface
    # ------------------------------------------------------------------

    def choose_play(self, view) -> List[Card]:
        self.stats["decisions"] += 1
        msg, entries = self.build_request(view)
        combos = [c for c in entries if c is not None]

        bot = self._ensure_bot()
        if bot is None:
            self.stats["fallbacks"] += 1
            self._count("load_error")
            return self._safe_play(view, combos)

        buf = io.StringIO()
        try:
            with _rng_guard(self.seed):
                with contextlib.redirect_stdout(buf):
                    raw = self._invoke(bot, msg, view)
        except Exception as exc:                     # noqa: BLE001
            self.stats["fallbacks"] += 1
            self._count(f"exception:{type(exc).__name__}")
            return self._safe_play(view, combos)

        cards = self._resolve(raw, msg["actionList"], entries, view)
        if cards is None or not self._validate(cards, view):
            if cards is not None:
                self._count("illegal_by_our_rules")
            self.stats["fallbacks"] += 1
            return self._safe_play(view, combos)

        self.stats["bot_answers"] += 1
        return cards


_MISS = object()


def _lookup_entry(entries: Sequence[Optional[Combo]],
                  key: Tuple[str, str, Tuple[str, ...]]):
    """Find the Combo whose competition encoding equals ``key``."""
    for combo in entries:
        if combo is None:
            if key == PASS_ACTION:
                return None
            continue
        if action_key(combo_to_action(combo)) == key:
            return combo
    return _MISS


@contextlib.contextmanager
def _rng_guard(seed: Optional[int]):
    """Seed the global RNG when a seed is configured (some bots randint).

    ``random`` state is process-global, so this is a best-effort
    determinism aid for the bots we call, not a hard isolation guarantee.
    """
    if seed is None:
        yield
        return
    import random
    saved = random.getstate()
    random.seed(seed)
    try:
        yield
    finally:
        random.setstate(saved)


def _tribute_result(view) -> list:
    """Public tribute log in the competition's [payer, receiver, card] shape."""
    out = []
    for rec in getattr(view, "tribute_records", None) or []:
        try:
            payer, receiver = rec["payer"], rec["receiver"]
            for key in ("paid", "returned"):
                card = rec.get(key)
                if card:
                    out.append([payer, receiver, card])
        except (TypeError, KeyError):
            continue
    return out
