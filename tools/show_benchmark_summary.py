"""Show the real eval store's matchups/ladder after the bot-label fix.

Before the fix every bot opponent collapsed into one "danlm-bot" row; this
prints what the chart endpoint will now produce.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from guandan.eval import store  # noqa: E402

s = store.benchmark_summary(limit=200)
print(f"runs_scanned={s.get('runs_scanned')}  unknown={s.get('unknown', {}).get('total')}")
print("\n--- ladder (win rate per participant) ---")
for m in s.get("ladder", []):
    ci = "" if m.get("ci_low") is None else f" CI[{m['ci_low']:.3f},{m['ci_high']:.3f}]"
    print(f"  {m['label']:<42} {m['wins']:>4}W-{m['losses']:<4}L "
          f"{'' if m.get('win_rate') is None else format(m['win_rate'], '.3f')}{ci}")
print("\n--- matchups ---")
for m in s.get("matchups", []):
    print(f"  {m['a']:<42} vs {m['b']:<24} {m['a_wins']}-{m['b_wins']} "
          f"({m['games']} games, reoriented={m.get('reoriented', 0)})")
