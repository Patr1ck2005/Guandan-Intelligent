"""Prompt templates and game-state-to-text serialization."""

from __future__ import annotations
import json

from typing import List, Tuple

from ...card import Card, Rank
from ...combo import Combo, ComboType

# ==================================================================
# System Prompt
# ==================================================================

SYSTEM_PROMPT = """You are an expert Guandan (掼蛋) player. Choose a legal play using only the supplied player's view. Other players' card identities are unknown; public counts, actions and tribute records are available.

Rules of this engine:
- Two decks, 108 cards, four players, 27 cards each. P0 partners P2; P1 partners P3.
- Single/pair/triple ranks: 2 < 3 < ... < A < level rank < small joker < big joker (remove the level rank from its ordinary position).
- Heart of the current level is wild. It substitutes any ordinary rank 2 through A, never a joker.
- SINGLE, PAIR, TRIPLE, TRIPLE+PAIR (triple and pair of different ranks) are legal.
- STRAIGHT has exactly 5 ranks. CONSECUTIVE_PAIRS has exactly 3 ranks (6 cards). CONSECUTIVE_TRIPLES has exactly 2 ranks (6 cards), without side cards.
- Sequences use natural face ranks, including 2 and the level rank at its natural position. Ace can be low in A2345, AA2233, AAA222, or high; no wraparound such as QKA23.
- BOMB: 4 through 10 cards of one ordinary rank including wild substitutions. More cards beats fewer, then compare effective rank.
- STRAIGHT_FLUSH: exactly 5 same-suit consecutive cards. Beats normal bombs of size 4 or 5; loses to bombs of size 6 or more.
- ROCKET: all four jokers, strongest of all.
- Following requires the same combo type and higher rank, or a winning bomb. Ordinary plays never beat bombs.
- Passing is legal only when responding to another player's play. A leader must play. Finished players are skipped; a trick clears when the other active players all pass. In this engine, when a finished winner would lead, the next active player clockwise receives the lead.
- Round placement determines winning team's level gain: partner finishes second +3, third +2, fourth +1.
- Do not confuse heuristic scores with probabilities. Win rates are unknown unless explicitly supplied by an estimator.

Favor efficient shedding, control and partnership; consider public action history. The legal candidate list is authoritative for this decision.
Candidate mode: return JSON {"choice": <listed index>, "reason": "<brief Chinese explanation>"}.
Free mode: return JSON {"play": [card IDs from your hand] or "pass", "reason": "<brief Chinese explanation>"}.
Use the mode requested by the user message. Never reveal hidden cards or invent them."""

# ==================================================================
# Combo type labels
# ==================================================================

COMBO_TYPE_LABEL: dict = {
    ComboType.SINGLE: "SINGLE",
    ComboType.PAIR: "PAIR",
    ComboType.TRIPLE: "TRIPLE",
    ComboType.TRIPLE_PAIR: "TRIPLE+PAIR",
    ComboType.STRAIGHT: "STRAIGHT",
    ComboType.CONSECUTIVE_PAIRS: "CONSECUTIVE_PAIRS",
    ComboType.CONSECUTIVE_TRIPLES: "CONSECUTIVE_TRIPLES",
    ComboType.NORMAL_BOMB: "BOMB",
    ComboType.STRAIGHT_FLUSH: "STRAIGHT_FLUSH",
    ComboType.ROCKET: "ROCKET",
}


# ==================================================================
# User message builder
# ==================================================================

def build_user_message(
    hand: Tuple[Card, ...],
    level: int,
    player_id: int,
    table_combo: Combo | None,
    table_last_player: int,
    trick_history: List[Tuple[int, Combo | None]],
    opponent_sizes: dict,
    finished: list,
    round_num: int,
    trick_num: int,
    candidates: List[Combo] | None = None,
    can_pass: bool = False,
    public_state: dict | None = None,
) -> str:
    teammate = (player_id + 2) % 4
    total = len(hand)

    lines = [
        f"Level {level} (Heart-{level}=WILD) | Round {round_num} Trick {trick_num}",
        f"Your position: P{player_id} | Teammate: P{teammate}",
        f"Your hand: {total} cards remaining",
        "",
    ]

    # === Hand ===
    lines.append("## Your Hand")
    lines.append(_hand_display(hand, level))
    lines.append("")

    # === Hand analysis ===
    lines.append("## Hand Analysis")
    lines.append(_hand_analysis(hand, level, candidates))
    lines.append("")

    # === Table ===
    lines.append("## Table")
    if table_combo is None:
        lines.append("Empty. You are the LEADER — play any valid combo.")
    else:
        who = "teammate" if table_last_player == teammate else "opponent"
        lines.append(
            f"{COMBO_TYPE_LABEL.get(table_combo.combo_type, '?')} "
            f"{' '.join(c.display for c in table_combo.cards)} "
            f"(rank={table_combo.main_rank.name}, {table_combo.length} cards)"
        )
        lines.append(f"Played by P{table_last_player} ({who})")
    lines.append("")

    # === Opponents ===
    lines.append("## Opponents")
    threats = []
    for p in range(4):
        if p == player_id:
            continue
        role = "teammate" if p == teammate else "opp"
        sz = opponent_sizes.get(p, 0)
        lines.append(f"P{p} ({role}): {sz} cards")
        if role == "opp" and sz <= 10:
            threats.append(f"P{p}")
    if threats:
        lines.append(f"DANGER: {', '.join(threats)} is close to winning!")
    lines.append("")

    # === Trick history ===
    if trick_history:
        lines.append("## Trick History")
        for pid, combo in trick_history[-8:]:
            if combo is None:
                lines.append(f"P{pid} passed")
            else:
                cards_str = " ".join(c.display for c in combo.cards)
                lines.append(
                    f"P{pid}: {COMBO_TYPE_LABEL.get(combo.combo_type, '?')} [{cards_str}]"
                )
        lines.append("")

    # === Candidates ===
    if public_state is not None:
        # One canonical view includes complete public history and tribute.
        # Avoid repeating hand/table/history in both prose and JSON.
        lines = ['## Public player-view snapshot (hidden hands unknown)',
                 json.dumps(public_state,ensure_ascii=False,sort_keys=True),
                 '## Hand Analysis', _hand_analysis(hand,level,candidates), '']
    if candidates is not None:
        lines.append("## Your Legal Plays")
        if can_pass:
            lines.append(f"0. PASS — keep all {total} cards, wait for better opportunity")
        for i, combo in enumerate(candidates):
            idx = i + 1 if can_pass else i
            cards_str = " ".join(c.display for c in combo.cards)
            remaining = total - combo.length
            wild_count = len(combo.wild_indices)
            tags = []
            if combo.is_bomb:
                tags.append("BOMB")
            if wild_count:
                wasteful = combo.combo_type in (ComboType.SINGLE, ComboType.PAIR)
                tags.append(f"WASTES {wild_count} WILD" if wasteful else f"uses {wild_count} wild")
            tag_str = f" [{', '.join(tags)}]" if tags else ""
            lines.append(
                f"{idx}. {COMBO_TYPE_LABEL.get(combo.combo_type, '?')} {cards_str} "
                f"| rank={combo.main_rank.name} | {combo.length} cards out, "
                f"{remaining} left{tag_str}"
            )
        lines.append("")
        if can_pass:
            lines.append("Choose carefully. Consider passing if no option is good.")
        else:
            lines.append("You MUST play. Pick the best option.")
        lines.append('Reply with ONLY: {"choice": <number>}')
    else:
        # Free mode
        lines.append("## Your Cards")
        lines.append("!!! WILD cards are precious — do NOT play them as singles !!!")
        lines.append("")
        for c in sorted(hand, key=lambda x: (x.rank.value, x.suit.value)):
            if c.is_wild(level):
                lines.append(f"  {c.id}: {c.display} ***WILD*** (any rank 3-A)")
            else:
                lines.append(f"  {c.id}: {c.display}")
        lines.append("")
        lines.append(
            'To PASS: {"play": "pass"}\n'
            'To play: {"play": [<card_id>, ...]}  // must form a valid combo'
        )

    return "\n".join(lines)


# ==================================================================
# Helpers
# ==================================================================

def _hand_display(hand: Tuple[Card, ...], level: int) -> str:
    """Group hand cards by rank for compact display."""
    by_rank: dict = {}
    for c in hand:
        by_rank.setdefault(c.rank, []).append(c)
    lines = []
    rank_order = sorted(by_rank.keys(), key=lambda r: r.value)
    for rank in rank_order:
        cards = by_rank[rank]
        card_strs = []
        for c in sorted(cards, key=lambda x: x.suit.value):
            mark = "(WILD)" if c.is_wild(level) else ""
            card_strs.append(f"{c.display}{mark}")
        lines.append(f"  {rank.name}: {' '.join(card_strs)}")
    return "\n".join(lines)


def _hand_analysis(
    hand: Tuple[Card, ...],
    level: int,
    candidates: List[Combo] | None,
) -> str:
    """Analyze hand composition to help the LLM reason strategically."""
    wilds = [c for c in hand if c.is_wild(level)]
    jokers = [c for c in hand if c.rank in (Rank.SMALL_JOKER, Rank.BIG_JOKER)]
    normals = [c for c in hand if not c.is_wild(level) and c.rank not in (Rank.SMALL_JOKER, Rank.BIG_JOKER)]

    lines = []
    if wilds:
        lines.append(f"Wild cards: {len(wilds)} ({', '.join(c.display for c in wilds)}) — extremely valuable, conserve them")

    if jokers:
        lines.append(f"Jokers: {len(jokers)} ({', '.join(c.display for c in jokers)})")

    if candidates:
        # Summarize candidate types available
        types_seen = set()
        bombs_available = 0
        large_combos = 0  # 4+ cards
        single_count = 0
        for c in candidates:
            types_seen.add(c.combo_type)
            if c.is_bomb:
                bombs_available += 1
            if c.length >= 4:
                large_combos += 1
            if c.combo_type == ComboType.SINGLE:
                single_count += 1

        type_names = sorted(COMBO_TYPE_LABEL.get(t, t.name) for t in types_seen)
        lines.append(f"Available play types: {', '.join(type_names)}")
        if large_combos:
            lines.append(f"Multi-card options (4+ cards): {large_combos} — clearing more cards per turn is efficient")
        if bombs_available:
            lines.append(f"Bombs available: {bombs_available} — use defensively, not as opener")
        if single_count:
            lines.append(f"Singles: {single_count} — only as last resort when no better option exists")
    else:
        lines.append(f"Normal cards: {len(normals)} | Wilds: {len(wilds)} | Jokers: {len(jokers)}")

    return "\n".join(lines)
