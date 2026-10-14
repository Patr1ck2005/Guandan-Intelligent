"""Inspect FableDan (portable GuanDan framework): weights, license, deps."""
import json
import re
import urllib.request

UA = {"User-Agent": "dsh-agent"}
API = "https://api.github.com/repos/lrx0716/FableDan/contents/"
RAW = "https://raw.githubusercontent.com/lrx0716/FableDan/main/"


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read().decode("utf-8", "replace")


print("=== fabledan/ ===")
for e in json.loads(get(API + "fabledan")):
    print(f"  {e['name']:<28} {e['size']:>9,}")

print("\n=== fabledan/botzone (if any) ===")
try:
    for e in json.loads(get(API + "fabledan/botzone")):
        print(f"  {e['name']:<28} {e['size']:>9,}")
except Exception as exc:                                     # noqa: BLE001
    print(f"  ({exc})")

PAT = re.compile(r"weight|checkpoint|ckpt|download|release|huggingface|\.npz|\.pt\b|model file|pretrained", re.I)
for name in ("README.md", "UPLOAD_GUIDE.md", "DESIGN.md"):
    print(f"\n=== {name}: weight/model-file mentions ===")
    text = get(RAW + name)
    for i, line in enumerate(text.splitlines(), 1):
        if PAT.search(line):
            print(f"  {i}: {line.strip()[:160]}")

print("\n=== LICENSE: first 30 lines ===")
for line in get(RAW + "LICENSE").splitlines()[:30]:
    print("  " + line.strip()[:150])
