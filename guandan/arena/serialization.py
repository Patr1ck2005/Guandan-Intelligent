"""Stable analysis projection shared by HTTP adapters."""
def _serialize_candidate(c: "CandidateResult", level: int) -> dict:
    """Serialize a CandidateResult to JSON-safe dict."""
    d = {
        "combo_type": c.combo_type,
        "cards": c.cards,
        "card_ids": c.card_ids,
        "score": c.score,
        "win_rate": c.win_rate,
        "reasoning": c.reasoning,
    }
    if c.detail:
        d["detail"] = c.detail
    return d


def _serialize_analyze_result(result: "AnalyzeResult", level: int, model_id: str, model_name: str, elapsed_ms: float) -> dict:
    """Serialize an AnalyzeResult to JSON-safe dict."""
    choice_dict = None
    if result.choice:
        choice_dict = {
            "combo_type": result.choice.combo_type,
            "cards": result.choice.cards,
            "card_ids": result.choice.card_ids,
            "win_rate": result.choice.win_rate,
            "score": result.choice.score,
            "reasoning": result.choice.reasoning,
        }

    return {
        "model_id": model_id,
        "model_name": model_name,
        "choice": choice_dict,
        "pass_chosen": result.pass_chosen,
        "candidates": [_serialize_candidate(c, level) for c in (result.candidates or [])],
        "metrics": {
            **result.metrics,
            "elapsed_ms": result.metrics.get("elapsed_ms", elapsed_ms),
            "timed_out": result.metrics.get("timed_out", False),
            "iterations": result.metrics.get("iterations", 0),
        },
    }


