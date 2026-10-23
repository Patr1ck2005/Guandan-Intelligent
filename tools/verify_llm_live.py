"""Explicit paid acceptance: one B.AI player, three MC-fast players, one deal."""
import argparse
import hashlib
import copy
import json
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time
from dataclasses import asdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guandan.ai.llm.agent import LLMAgent
from guandan.ai.llm.config import LLMConfig
from guandan.ai.llm.coach import CoachSession
from guandan.ai.llm.context import public_snapshot
from guandan.eval.selfplay import build_player_agent
from guandan.game import Game
from guandan.rules import RulesEngine
from guandan.eval.store import CURRENT_RULES_VERSION


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paid", action="store_true", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    cfg = LLMConfig(provider="bai", use_cache=False)
    if not cfg.api_key:
        raise SystemExit("BAI_API_KEY must be available in this process environment")
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    receipt = {"purpose": "runtime acceptance, not playing-strength evidence", "seed": 20261024,
        "rules_version": CURRENT_RULES_VERSION,
        "source_sha256": {p.as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sorted(Path("guandan").rglob("*.py"))},
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "dirty_worktree": bool(subprocess.check_output(["git", "status", "--porcelain"])),
        "llm_config": cfg.public(), "status": "running", "legal": 0, "illegal": 0}
    def save():
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    class ObservedLLM(LLMAgent):
        initial_view = None
        def choose_play(self, view):
            if self.initial_view is None:
                self.initial_view = copy.deepcopy(view)
                receipt["initial_player_snapshot"] = public_snapshot(view)
                assert len(view.my_hand) == 27
            cards = super().choose_play(view)
            legal = RulesEngine(view.level).validate_play(cards, view.my_hand, view.table,
                view.player_id, view.finished_positions).is_legal
            receipt["legal" if legal else "illegal"] += 1
            receipt["llm"] = self.usage_summary()
            save()
            print(json.dumps({k:self.last_decision.get(k) for k in ("decision_id", "model", "decision_source", "elapsed_ms", "tokens", "error_category")}), flush=True)
            assert legal
            return cards
    random.seed(receipt["seed"])
    llm = ObservedLLM(cfg)
    mc = {"id": "mc", "num_samples": 8, "time_limit_ms": 2000, "inner": "fast", "enumerator": "top_n"}
    receipt["other_players"] = mc
    game = Game([llm] + [build_player_agent(mc) for _ in range(3)], rng=random.Random(receipt["seed"]))
    start = time.monotonic()
    save()
    try:
        result = game._play_round()
        receipt["round_result"] = asdict(result)
        receipt["public_actions"] = len(game.action_log)
        receipt["round_elapsed_s"] = time.monotonic() - start
        receipt["llm"] = llm.usage_summary()
        receipt["round_complete"] = len(result.positions) == 4
        latencies = sorted(d["elapsed_ms"] for d in llm.decisions if d["decision_source"] != "forced")
        receipt["latency_ms"] = {"p50": statistics.median(latencies), "p95": latencies[min(len(latencies)-1, int(len(latencies)*.95))]}
        receipt["fallback_rate"] = llm._stats["fallback"] / max(1, llm._stats["total"])
        save()
        coach = CoachSession(llm.initial_view, cfg)
        receipt["coach_snapshot_id"] = coach.snapshot_id
        receipt["coach"] = []
        for question in ["分析这个局面的主要取舍，引用一个合法候选；胜率未知时请直接说明未知。", "为什么保留炸弹可能有价值？继续针对刚才同一个快照，简短解释。"]:
            receipt["coach"].append(coach.ask(question))
            save()
        receipt["status"] = "passed" if receipt["round_complete"] and receipt["illegal"] == 0 and llm._stats["success"] > 0 else "failed"
    except Exception as exc:
        receipt["status"] = "failed"
        receipt["error_type"] = type(exc).__name__
        print("Acceptance failed: " + type(exc).__name__, flush=True)
    finally:
        if game._executor:
            game._executor.shutdown(wait=False, cancel_futures=True)
        receipt["elapsed_s"] = time.monotonic() - start
        save()
    print(json.dumps({k:receipt.get(k) for k in ("status", "legal", "illegal", "fallback_rate", "latency_ms", "elapsed_s")}), flush=True)


if __name__ == "__main__":
    main()
