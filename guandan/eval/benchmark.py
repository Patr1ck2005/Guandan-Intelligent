"""Scenario benchmark independent of Flask and background job globals."""
import time
from .common import _build_view, _make_arena_agent
from .metrics import agreement_rate, is_correct, wilson_interval
def run_scenario_benchmark(scenarios, model_profiles, perspective: int = 0,
                           progress_cb=None, live_cb=None, agent_factory=None) -> dict:
    """Run models across scenarios. ``progress_cb(done, total, message)`` is
    called after each (scenario, model) is evaluated; ``live_cb(detail)``
    carries the partial leaderboard + current cell for the live dashboard."""
    results = []
    by_model = {}
    total = len(scenarios) * len(model_profiles)
    done = 0

    for si, scenario in enumerate(scenarios):
        view = _build_view(scenario, perspective)
        for mi, entry in enumerate(model_profiles):
            mid = entry.get("id", entry) if isinstance(entry, dict) else entry
            label = entry.get("label") if isinstance(entry, dict) else None
            agent, name = (agent_factory or _make_arena_agent)(entry if isinstance(entry, dict) else {"id": mid})
            name = label or name or mid
            if mid == "llm":
                from ..ai.llm.identity import profile_identity
                mid = profile_identity(entry)
                name = f"{name} · {mid}"

            if agent is None:
                results.append({"scenario_id": scenario.id, "scenario_name": scenario.name,
                                "model": mid, "model_name": name, "error": "unknown model",
                                "correct": False, "elapsed_ms": 0})
            else:
                t0 = time.time()
                try:
                    r = agent.analyze(view)
                except Exception as e:
                    results.append({"scenario_id": scenario.id, "scenario_name": scenario.name,
                                    "model": mid, "model_name": name, "error": str(e),
                                    "correct": False, "elapsed_ms": 0})
                else:
                    elapsed = (time.time() - t0) * 1000
                    choice = r.choice
                    correct = is_correct(
                        choice.card_ids if choice else [], scenario.expected_play,
                        scenario.expected_pass, r.pass_chosen)

                    results.append({
                        "scenario_id": scenario.id, "scenario_name": scenario.name,
                        "category": scenario.category, "model": mid, "model_name": name,
                        "choice_type": choice.combo_type if choice else "NONE",
                        "chosen_cards": choice.cards if choice else [],
                        "pass_chosen": r.pass_chosen, "correct": correct,
                        "elapsed_ms": r.metrics.get("elapsed_ms", elapsed),
                        "fallback": bool(r.metrics.get("fallback", False)),
                        "metrics": r.metrics,
                        "difficulty": scenario.difficulty,
                    })

                    s = by_model.setdefault(mid, {"correct": 0, "total": 0, "ms": 0.0, "name": name})
                    s["correct"] += int(correct)
                    s["total"] += 1
                    s["ms"] += elapsed
                    if r.metrics.get("provider"):
                        counts = s.setdefault("llm_counts", {"llm": 0, "cache": 0, "fallback": 0, "forced": 0})
                        counts[r.metrics["decision_source"]] += 1
                        s["tokens"] = s.get("tokens", 0) + r.metrics.get("tokens", 0)
                        s.setdefault("actual_models", set()).add(r.metrics["model"])

            done += 1
            if progress_cb:
                progress_cb(done, total,
                            f"场景 {si + 1}/{len(scenarios)} · {scenario.name} · "
                            f"模型 {mi + 1}/{len(model_profiles)} · {name}")
            if live_cb:
                partial = [{
                    "model": mid_, "model_name": s["name"],
                    "accuracy": round(s["correct"] / s["total"] * 100, 1),
                    "wilson": [round(v * 100, 1) for v in wilson_interval(s["correct"], s["total"])],
                    "correct": s["correct"], "total": s["total"],
                    "avg_ms": round(s["ms"] / s["total"], 1),
                } for mid_, s in by_model.items()]
                partial.sort(key=lambda x: x["accuracy"], reverse=True)
                last = results[-1] if results else {}
                live_cb({
                    "si": si + 1, "n_scenarios": len(scenarios),
                    "scenario_name": scenario.name,
                    "mi": mi + 1, "n_models": len(model_profiles),
                    "model_name": name,
                    "done": done, "total": total,
                    "last_correct": bool(last.get("correct")),
                    "last_ms": round(float(last.get("elapsed_ms") or 0), 1),
                    "matrix": [[r.get("correct"), r.get("error")]
                               for r in results],
                    "partial_summary": partial,
                })

    summary = []
    for mid, s in by_model.items():
        accuracy = round(s["correct"] / s["total"] * 100, 1) if s["total"] else 0
        lo, hi = wilson_interval(s["correct"], s["total"])
        summary.append({
            "model": mid, "model_name": s["name"],
            "accuracy": accuracy,
            "wilson": [round(lo * 100, 1), round(hi * 100, 1)],  # 95% CI (pp)
            "agreement_rate": (round(agreement_rate(s.get("labels", [])), 3)
                               if s.get("labels") else None),
            "avg_ms": round(s["ms"] / s["total"], 1) if s["total"] else 0,
            "correct": s["correct"], "total": s["total"],
            "llm_counts": s.get("llm_counts"), "tokens": s.get("tokens"),
            "actual_models": sorted(s.get("actual_models", [])), "cost_usd": None,
        })
    summary.sort(key=lambda x: x["accuracy"], reverse=True)
    return {"results": results, "summary": summary}
