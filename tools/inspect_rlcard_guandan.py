"""Inspect rlcard-guandan's layout and inference dependencies (MIT project).

Goal: does it expose a portable (Windows/CPU) strong agent we can adopt as an
external anchor, and what does running it require?
"""
import json
import urllib.request

UA = {"User-Agent": "dsh-agent"}
API = "https://api.github.com/repos/Choysang/rlcard-guandan/contents/"


def ls(path):
    with urllib.request.urlopen(urllib.request.Request(API + path, headers=UA),
                                timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def walk(path="", depth=0, max_depth=2):
    try:
        entries = ls(path)
    except Exception as exc:                                     # noqa: BLE001
        print("  " * depth + f"(skip {path}: {exc})")
        return
    for e in sorted(entries, key=lambda x: (x["type"], x["name"])):
        print("  " * depth + f"{e['name']:<34} {e['type']:<4} {e['size']:>10,}")
        if e["type"] == "dir" and depth < max_depth:
            walk(e["path"], depth + 1, max_depth)


walk("guandan_rlcard", 0, 2)
print("\n--- repo top-level dirs of interest ---")
for d in ("examples", "docs"):
    print(f"[{d}]")
    try:
        for e in ls(d):
            print(f"  {e['name']:<40} {e['size']:>8,}")
    except Exception as exc:                                     # noqa: BLE001
        print(f"  (skip: {exc})")
