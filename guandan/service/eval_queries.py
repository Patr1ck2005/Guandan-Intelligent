"""Administrative history HTTP projections, without legacy job state."""
import json
from flask import request, jsonify
from ..ai.llm.config import public_config
from ..eval.scenario_bank import get_bank, scenario_json


def list_scenarios():
    bank = get_bank()
    args = request.args
    scenarios = bank.filter(
        category=args.get("category") or None,
        source=args.get("source") or None,
        difficulty=args.get("difficulty") or None,
        level=int(args.get("level")) if args.get("level") else None,
    )
    return jsonify({
        "scenarios": [scenario_json(s) for s in scenarios],
        "counts": bank.counts(),
    })

def history():
    from ..eval.store import list_runs
    kind = request.args.get("kind") or None
    try:
        limit = min(int(request.args.get("limit", 50)), 200)
    except ValueError:
        limit = 50
    limit = max(1, limit)
    return jsonify({"runs": list_runs(kind=kind, limit=limit)})

def history_detail(run_id):
    from ..eval.store import get_run
    run = get_run(run_id)
    if run is None:
        return jsonify({"error": "run not found"}), 404
    return jsonify(run)

def benchmark_charts():
    """Chart series derived from the persisted history (ladder / matchups /
    timeline). Read-only; tolerates malformed rows and an empty DB."""
    from ..eval.store import benchmark_summary
    try:
        limit = min(int(request.args.get("limit", 200)), 2000)
    except (TypeError, ValueError):
        limit = 200
    return jsonify(benchmark_summary(limit=max(1, limit), era=request.args.get("era", "current")))

def export_run(run_id):
    from ..eval.store import get_run
    from flask import Response
    run = get_run(run_id)
    if run is None:
        return jsonify({"error": "run not found"}), 404
    fmt = request.args.get("format", "json")
    if fmt == "json":
        return Response(
            json.dumps(run, ensure_ascii=False, indent=2, default=str),
            mimetype="application/json",
            headers={"Content-Disposition":
                     f"attachment; filename=guandan_run_{run_id}.json"})
    if fmt == "csv":
        lines = ["model_id,model_name,accuracy,elo,wins,losses,avg_ms"]
        rows = list(run.get("models") or [])
        if not rows:
            # benchmark/tuner/regression/generate keep their per-model data in
            # the summary — synthesize rows so the CSV is not just a header.
            summary = run.get("summary") or {}
            entries = summary.get("summary") if isinstance(summary.get("summary"), list) else []
            if not entries and isinstance(summary.get("models"), list):
                entries = summary["models"]
            if not entries and run.get("kind") == "benchmark":
                entries = summary.get("models") or []
            for i, s in enumerate(entries or []):
                rows.append({
                    "model_id": s.get("model") or s.get("model_id") or f"model_{i + 1}",
                    "model_name": s.get("model_name") or s.get("model") or f"model_{i + 1}",
                    "accuracy": s.get("accuracy"),
                    "elo": s.get("elo") or s.get("rating"),
                    "wins": s.get("correct") if s.get("wins") is None else s.get("wins"),
                    "losses": (s.get("total", 0) - s.get("correct", 0))
                              if s.get("wins") is None and s.get("total") is not None else s.get("losses"),
                    "avg_ms": s.get("avg_ms"),
                })
            if not rows and run.get("kind") == "match":
                s = run.get("summary") or {}
                rows.append({"model_id": "A", "model_name": "A",
                             "accuracy": None, "elo": None,
                             "wins": s.get("a_wins"), "losses": s.get("b_wins"),
                             "avg_ms": None})
                rows.append({"model_id": "B", "model_name": "B",
                             "accuracy": None, "elo": None,
                             "wins": s.get("b_wins"), "losses": s.get("a_wins"),
                             "avg_ms": None})
        for m in rows:
            lines.append(",".join(str(x) if x is not None else ""
                                  for x in [m.get("model_id"),
                                            _csv_escape(m.get("model_name")),
                                            m.get("accuracy"), m.get("elo"),
                                            m.get("wins"), m.get("losses"),
                                            m.get("avg_ms")]))
        return Response("\n".join(lines), mimetype="text/csv",
                        headers={"Content-Disposition":
                                 f"attachment; filename=guandan_run_{run_id}.csv"})
    if fmt == "html":
        html = _render_report_html(run)
        return Response(html, mimetype="text/html")
    return jsonify({"error": f"unknown format: {fmt}"}), 400

def regression_latest():
    from ..eval.store import get_baseline, list_runs
    runs = list_runs(kind="regression", limit=1)
    if not runs:
        return jsonify({"run": None, "baseline_run_id": None})
    r = runs[0]
    baseline = get_baseline("regression")
    return jsonify({"run": r,
                    "verdict": (r.get("summary") or {}).get("verdict"),
                    "baseline_run_id": baseline.get("id") if baseline else None})

def regression_save_baseline():
    from ..eval.store import get_run, save_baseline
    data = public_config(request.get_json(silent=True) or {})
    run_id = _to_int(data.get("run_id", 0), 0)
    if not run_id:
        return jsonify({"error": "run_id required"}), 400
    run = get_run(run_id)
    if run is None:
        return jsonify({"error": "run not found"}), 404
    # Marking a benchmark/match run as baseline used to succeed silently and
    # then be ignored by the regression comparison (kind filter) — reject it.
    if run.get("kind") != "regression":
        return jsonify({"error": f"只有回归运行可设为基线（#{run_id} 的类型是 {run.get('kind')}）"}), 400
    ok = save_baseline(run_id)
    if not ok:
        return jsonify({"error": "run not found"}), 404
    return jsonify({"saved": True, "run_id": run_id})

def tuner_best():
    from ..eval.store import list_runs
    runs = list_runs(kind="tuner", limit=1)
    if not runs:
        return jsonify({"run": None})
    return jsonify({"run": runs[0],
                    "best": (runs[0].get("summary") or {}).get("best")})

def _to_int(v, dflt, lo=None, hi=None):
    """Garbage-tolerant int coercion with optional clamping."""
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = dflt
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n

def _csv_escape(v):
    if v is None:
        return ""
    s = str(v)
    # Formula-injection guard: cells starting with =+-@ execute as formulas
    # in Excel/LibreOffice. model_name is user-editable, so prefix a tick.
    if s.startswith(("=", "+", "-", "@")):
        s = "'" + s
    if "," in s or '"' in s or "\n" in s:
        return '"' + s.replace('"', '""') + '"'
    return s

def _render_report_html(run: dict) -> str:
    """Self-contained single-file report: inline CSS + tables + params."""
    models = run.get("models", [])
    model_rows = "".join(
        f"<tr><td>{_h(m.get('model_id'))}</td><td>{_h(m.get('model_name'))}</td>"
        f"<td>{_h(m.get('accuracy'))}</td><td>{_h(m.get('elo'))}</td>"
        f"<td>{_h(m.get('wins'))} / {_h(m.get('losses'))}</td>"
        f"<td>{_h(m.get('avg_ms'))}</td></tr>"
        for m in models) or '<tr><td colspan="6">无模型数据</td></tr>'
    params = json.dumps(run.get("params") or {}, ensure_ascii=False,
                        indent=2, default=str)
    summary = json.dumps(run.get("summary") or {}, ensure_ascii=False,
                         indent=2, default=str)
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<title>掼蛋评估报告 #{run.get('id')} · {_h(run.get('kind'))}</title>
<style>
body {{ font-family:'Segoe UI',system-ui,sans-serif; max-width:860px; margin:24px auto; padding:0 16px; color:#222; }}
h1 {{ font-size:1.3em; border-bottom:2px solid #daa520; padding-bottom:6px; }}
h2 {{ font-size:1.05em; color:#8a6508; margin-top:22px; }}
table {{ border-collapse:collapse; width:100%; font-size:0.9em; }}
th, td {{ border:1px solid #ddd; padding:5px 9px; text-align:left; }}
th {{ background:#f7f3e8; }}
pre {{ background:#f6f6f6; border:1px solid #e3e3e3; border-radius:6px; padding:10px; overflow-x:auto; font-size:0.8em; }}
.meta {{ color:#666; font-size:0.85em; }}
footer {{ margin-top:30px; color:#999; font-size:0.75em; border-top:1px solid #eee; padding-top:8px; }}
</style></head><body>
<h1>掼蛋评估报告 #{run.get('id')} — {_h(run.get('kind'))}</h1>
<p class="meta">时间(UTC): {_h(run.get('ts_utc'))} · git: {_h(run.get('git_commit')) or '-'} ·
seed: {_h(run.get('seed'))} · notes: {_h(run.get('notes')) or '-'}</p>
<h2>模型明细</h2>
<table><tr><th>模型ID</th><th>名称</th><th>准确率</th><th>Elo</th><th>胜/负</th><th>平均耗时(ms)</th></tr>
{model_rows}</table>
<h2>参数快照</h2><pre>{_h(params)}</pre>
<h2>结果摘要</h2><pre>{_h(summary)}</pre>
<footer>Guandan Intelligent · 自包含单文件报告 · 生成于 {_h(run.get('ts_utc'))}</footer>
</body></html>"""

def _h(v) -> str:
    """HTML-escape any value for the report template."""
    from markupsafe import escape
    return str(escape(v if v is not None else "-"))

def install(app):
    app.add_url_rule('/api/eval/scenarios',"eval_api.list_scenarios",list_scenarios,methods=['GET'])
    app.add_url_rule('/api/eval/history',"eval_api.history",history,methods=['GET'])
    app.add_url_rule('/api/eval/history/<int:run_id>',"eval_api.history_detail",history_detail,methods=['GET'])
    app.add_url_rule('/api/eval/benchmark/summary',"eval_api.benchmark_charts",benchmark_charts,methods=['GET'])
    app.add_url_rule('/api/eval/export/<int:run_id>',"eval_api.export_run",export_run,methods=['GET'])
    app.add_url_rule('/api/eval/regression/latest',"eval_api.regression_latest",regression_latest,methods=['GET'])
    app.add_url_rule('/api/eval/regression/baseline',"eval_api.regression_save_baseline",regression_save_baseline,methods=['POST'])
    app.add_url_rule('/api/eval/tuner/best',"eval_api.tuner_best",tuner_best,methods=['GET'])
