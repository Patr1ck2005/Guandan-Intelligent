"""Fetch DanLM's checkpoints and key sources over plain HTTPS.

git clone stalled against this machine's fake-IP proxy, but plain HTTPS GETs
work (proven against api.github.com). Downloads are resumable-ish: a file that
already has the expected size is skipped.
"""
import os
import sys
import urllib.request

RAW = "https://raw.githubusercontent.com/dashidhy/DanLM/main/"
OUT = r"D:\Dev\Projects\Personal\Guandan-Intelligent\data\external\DanLM"

FILES = [
    ("ckpts/DanZero_v3/v3_default_param_cycle000007000_int8.onnx", 2_411_495),
    ("ckpts/DanZero_v3_rep_v1t/v3_rep_v1t_best_eval_001_int8.onnx", 2_614_759),
    # The .pt checkpoints are deliberately NOT fetched: their model code ships
    # only as darwin (macOS) Cython binaries, so a state_dict cannot be loaded
    # without reimplementing the architecture from scratch. The ONNX graphs are
    # self-describing and stay usable.
    ("LICENSE", None),
    ("README.md", None),
]


def fetch(path, expected):
    dest = os.path.join(OUT, path.replace("/", os.sep))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    if os.path.exists(dest) and expected and os.path.getsize(dest) == expected:
        print(f"skip (complete) {path}", flush=True)
        return
    url = RAW + path
    print(f"get  {path}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "dsh-agent"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        total = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            total += len(chunk)
    size = os.path.getsize(dest)
    flag = "" if expected is None or size == expected else "  <-- SIZE MISMATCH"
    print(f"ok   {path}: {size:,} bytes{flag}", flush=True)


for path, expected in FILES:
    try:
        fetch(path, expected)
    except Exception as e:                                       # noqa: BLE001
        print(f"FAIL {path}: {e}", flush=True)
        sys.exit(1)
print("done", flush=True)
