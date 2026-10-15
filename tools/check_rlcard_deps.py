"""Is rlcard available, and what does the rlcard-guandan package need?"""
import importlib

for name in ("rlcard", "torch", "tensorflow"):
    try:
        mod = importlib.import_module(name)
        print(f"{name:12s} {getattr(mod, '__version__', '?')}")
    except Exception:
        print(f"{name:12s} MISSING")
