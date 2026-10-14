"""Report which ML runtimes are available for the DanLM/DanZero checkpoints."""
import importlib

for name in ("onnxruntime", "onnx", "torch", "numpy"):
    try:
        mod = importlib.import_module(name)
        print(f"{name:12s} {getattr(mod, '__version__', '?')}")
    except Exception:
        print(f"{name:12s} MISSING")
