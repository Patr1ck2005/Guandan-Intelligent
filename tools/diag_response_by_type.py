"""One-off: group the response-arms values by lead type (which response
decisions do we answer worst?). Reads the newest response_arms_*.json."""

from __future__ import annotations

import glob
import json
import sys

sys.path.insert(0, ".")

from collections import defaultdict

rows = json.load(open(sorted(glob.glob("data/bench/response_arms_*.json"))[-1],
                       encoding="utf-8"))
arms = ["blind", "bot", "mc-inf-8", "mc-blind-8", "mc-fast-8"]
g = defaultdict(lambda: defaultdict(list))
for r in rows:
    lt = r["lead_type"]
    for a in arms:
        if r.get(a) is not None:
            g[lt][a].append(r[a] - r["mean"])

hdr = f"{'lead_type':18s} {'n':>3s}  " + "  ".join(f"{a:>10s}" for a in arms)
print(hdr)
for lt, d in sorted(g.items(),
                    key=lambda kv: -sum(len(v) for v in kv[1].values())):
    n = len(d[arms[0]])
    cells = []
    for a in arms:
        v = d[a]
        cells.append(f"{sum(v)/len(v):+10.4f}" if v else "         -")
    print(f"{lt:18s} {n:3d}  " + "  ".join(cells))
