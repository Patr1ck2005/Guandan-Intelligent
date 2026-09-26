"""Adapter fidelity check: does our harness transmit the bots faithfully?

Why this matters: our adapter reconstructs the competition JSON protocol from
the bots' own readers, so "our model lost to the bot" is only meaningful if
the harness passes the bot's strategy through rather than scrambling it.

The vendored bots come with a known strength ordering (DanLM's README names
fin-njupt-guandan-ai as its strongest baseline). If that ordering is
reproduced here - and is transitive - the protocol reconstruction is
faithful enough to trust as an external anchor. If the results are near
random, the adapter is distorting behaviour and the anchor is worthless.

Usage:
    python tools/check_adapter_fidelity.py [n_games] [seed]
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

import logging
logging.disable(logging.CRITICAL)

from guandan.eval.selfplay import run_match

REFERENCE = "fin-njupt-guandan-ai"
PAIRS = [
    (REFERENCE, "2nd-egg-pancake"),
    (REFERENCE, "fin-caiji"),
    (REFERENCE, "fin-guanglan-iot"),
    ("fin-caiji", "2nd-egg-pancake"),
]


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 62000
    rows = []
    for a, b in PAIRS:
        m = run_match({"id": "danlm-bot", "label": a, "bot": a},
                      {"id": "danlm-bot", "label": b, "bot": b},
                      n_games=n, base_seed=seed, agent_timeout_ms=30000,
                      max_workers=4)
        rows.append((a, b, m.a_wins, m.b_wins, m.errors, m.elapsed_s))
        print(f"{a:26s} {m.a_wins}-{m.b_wins} {b:22s} "
              f"errors={m.errors} elapsed={m.elapsed_s:.0f}s", flush=True)

    # Sanity: the reference should beat every other wired bot.
    refs = [(a, b, w, l) for a, b, w, l, _, _ in rows if a == REFERENCE]
    ok = all(w > l for _, _, w, l in refs)
    print(f"\nreference {REFERENCE} beat every opponent: {ok}")
    if not ok:
        print("WARNING: the known-strongest bot did not dominate - the "
              "adapter or the protocol reconstruction is suspect, and any "
              "external strength claim built on it is invalid.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
