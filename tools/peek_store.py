"""Read-only peek at the latest match runs in the eval store."""

from __future__ import annotations

import sqlite3

con = sqlite3.connect("data/eval_history.db")
rows = con.execute(
    "select id, ts_utc, seed, params_json, result_summary_json, notes "
    "from runs where kind='match' order by id desc limit 8").fetchall()
for r in rows:
    print(f"#{r[0]} {r[1]} seed={r[2]} | {str(r[5])[:38]}")
    print(f"    params: {str(r[3])[:100]}")
    print(f"    result: {str(r[4])[:100]}")
