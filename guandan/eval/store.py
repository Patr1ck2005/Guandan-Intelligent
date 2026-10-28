"""SQLite-backed evaluation history store.

Persists every finished eval-lab job (benchmark / match / round_robin /
tuner / regression) so experiments accumulate instead of evaporating with
the in-memory job dict. Zero external dependencies (stdlib sqlite3).

Design notes:
  - Single connection guarded by a process-wide lock; WAL journal so the
    Flask request threads reading history never block on a job thread
    writing a result.
  - Store failures NEVER break the job that produced the result —
    store_run() swallows and logs; the eval lab degrades to in-memory.
  - The DB lives in data/eval_history.db (gitignored).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import re
from functools import lru_cache
import time
from datetime import datetime, timezone
from typing import List, Optional

from guandan.logging import game_logger

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc TEXT NOT NULL,
    epoch_s REAL NOT NULL,
    kind TEXT NOT NULL,
    params_json TEXT NOT NULL,
    seed INTEGER,
    result_summary_json TEXT,
    git_commit TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS run_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    model_id TEXT NOT NULL,
    model_name TEXT,
    accuracy REAL,
    elo REAL,
    wins INTEGER,
    losses INTEGER,
    avg_ms REAL,
    extra_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_kind ON runs(kind);
CREATE INDEX IF NOT EXISTS idx_runs_epoch ON runs(epoch_s);
CREATE INDEX IF NOT EXISTS idx_run_models_run ON run_models(run_id);
"""

_DEFAULT_DB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", "eval_history.db")
_conn: Optional[sqlite3.Connection] = None
from ..runtime import current_resources


class HistoryDatabase:
    def __init__(self,path):
        self.path=str(path)
        self.lock=threading.RLock()
        self.connection=None

    def connect(self):
        with self.lock:
            if self.connection is None:
                os.makedirs(os.path.dirname(self.path),exist_ok=True)
                self.connection=sqlite3.connect(self.path,check_same_thread=False)
                self.connection.execute('PRAGMA journal_mode=WAL')
                self.connection.executescript(_SCHEMA)
                self.connection.commit()
            return self.connection

    def close(self):
        with self.lock:
            if self.connection is not None:
                self.connection.close()
                self.connection=None


class _HistoryLock:
    def __init__(self):
        self.legacy=threading.RLock()

    def __enter__(self):
        resources=current_resources.get()
        (resources.history.lock if resources else self.legacy).acquire()

    def __exit__(self,*args):
        resources=current_resources.get()
        (resources.history.lock if resources else self.legacy).release()


_lock = _HistoryLock()
_TEST_DB: Optional[str] = None


def _get_conn(db_path: Optional[str] = None) -> sqlite3.Connection:
    global _conn
    resources=current_resources.get()
    if resources is not None:
        if db_path is not None and os.path.abspath(db_path)!=os.path.abspath(resources.history.path):
            raise ValueError('History path does not match the active application')
        return resources.history.connect()
    with _lock:
        if _conn is None:
            path = db_path or os.environ.get("GUANDAN_EVAL_DB") or _TEST_DB or _DEFAULT_DB
            os.makedirs(os.path.dirname(path), exist_ok=True)
            _conn = sqlite3.connect(path, check_same_thread=False)
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.execute("PRAGMA synchronous=NORMAL")
            _conn.executescript(_SCHEMA)
            _conn.commit()
        return _conn


def reset_for_tests(db_path: Optional[str] = None):
    """Close and drop the cached connection (tests point it at a tmp file)."""
    global _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
        _conn = None
    if db_path:
        os.environ["GUANDAN_EVAL_DB"] = db_path
    elif _TEST_DB:
        os.environ["GUANDAN_EVAL_DB"] = _TEST_DB
    else:
        os.environ.pop("GUANDAN_EVAL_DB", None)


def _git_commit() -> Optional[str]:
    try:
        import subprocess
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
            cwd=os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__)))))
        if out.returncode == 0:
            return out.stdout.strip()
    except Exception:
        pass
    return None


def store_run(kind: str, params: dict, result: dict,
              seed: Optional[int] = None, notes: Optional[str] = None,
              db_path: Optional[str] = None) -> Optional[int]:
    """Persist one finished job. Returns the run id (or None on failure).

    Never raises: a broken store must not fail the eval job that produced
    the result.
    """
    try:
        from ..ai.llm.config import public_config
        params, result = public_config(params), public_config(result)
        conn = _get_conn(db_path)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        params = dict(params, rules_version=params.get("rules_version", CURRENT_RULES_VERSION))
        summary = _extract_summary(kind, result)
        git_sha = _git_commit()  # subprocess (≤5s) must not hold the DB lock
        with _lock:
            cur = conn.execute(
                "INSERT INTO runs(ts_utc, epoch_s, kind, params_json, seed,"
                " result_summary_json, git_commit, notes)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (ts, time.time(), kind, json.dumps(params, ensure_ascii=False,
                                                   default=str),
                 seed, json.dumps(summary, ensure_ascii=False, default=str),
                 git_sha, notes))
            run_id = cur.lastrowid
            rows = _extract_model_rows(kind, result)
            conn.executemany(
                "INSERT INTO run_models(run_id, model_id, model_name,"
                " accuracy, elo, wins, losses, avg_ms, extra_json)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                [(run_id, r["model_id"], r.get("model_name"),
                  r.get("accuracy"), r.get("elo"), r.get("wins"),
                  r.get("losses"), r.get("avg_ms"),
                  json.dumps(r.get("extra"), ensure_ascii=False, default=str)
                  if r.get("extra") else None) for r in rows])
            conn.commit()
        return run_id
    except Exception as e:
        try:
            game_logger.warning("eval_store_failed", error=str(e))
        except Exception:
            pass
        return None


def _extract_summary(kind: str, result: dict) -> dict:
    """Compact per-kind summary stored alongside the full result ref."""
    if not isinstance(result, dict):
        return {"raw": str(result)[:500]}
    if kind == "benchmark":
        return {"summary": result.get("summary", []),
                "llm_decisions": [r for r in result.get("results", [])
                                  if isinstance(r, dict) and isinstance(r.get("metrics"), dict)
                                  and r["metrics"].get("provider")],
                "n_results": len(result.get("results", []))}
    if kind in ("match",):
        return {"a": result.get("a"), "b": result.get("b"),
                "n_games": result.get("n_games"),
                "a_wins": result.get("a_wins"), "b_wins": result.get("b_wins"),
                "errors": result.get("errors"),
                "llm_games": [g for g in result.get("games", []) if isinstance(g, dict) and g.get("llm")],
                "elapsed_s": result.get("elapsed_s")}
    if kind == "round_robin":
        return {"ranking": result.get("ranking", []),
                "llm_matches": [_extract_summary("match", m) for m in result.get("matches", [])
                                if any(g.get("llm") for g in m.get("games", []))]}
    # tuner / regression / generic: store everything JSON-safe
    try:
        json.dumps(result, ensure_ascii=False, default=str)
        return result
    except (TypeError, ValueError):
        return {"raw": str(result)[:500]}


def _extract_model_rows(kind: str, result: dict) -> List[dict]:
    rows: List[dict] = []
    if kind == "benchmark":
        for s in result.get("summary", []):
            rows.append({"model_id": s.get("model"), "model_name": s.get("model_name"),
                         "accuracy": s.get("accuracy"), "avg_ms": s.get("avg_ms"),
                         "extra": {"correct": s.get("correct"), "total": s.get("total"),
                                   "llm_counts": s.get("llm_counts"), "actual_models": s.get("actual_models"), "tokens": s.get("tokens")}})
    elif kind == "match":
        n = max(1, (result.get("a_wins") or 0) + (result.get("b_wins") or 0))
        rows.append({"model_id": "A", "model_name": (result.get("a") or {}).get("id"),
                     "wins": result.get("a_wins"), "losses": result.get("b_wins"),
                     "accuracy": round(100.0 * (result.get("a_wins") or 0) / n, 1)})
        rows.append({"model_id": "B", "model_name": (result.get("b") or {}).get("id"),
                     "wins": result.get("b_wins"), "losses": result.get("a_wins"),
                     "accuracy": round(100.0 * (result.get("b_wins") or 0) / n, 1)})
    elif kind == "round_robin":
        for r in result.get("ranking", []):
            rows.append({"model_id": _model_label(r.get("model")),
                         "model_name": _model_label(r.get("model")),
                         "elo": r.get("rating"), "wins": r.get("wins"),
                         "losses": r.get("losses")})
    return rows


def list_runs(kind: Optional[str] = None, limit: int = 50,
              db_path: Optional[str] = None) -> List[dict]:
    """Most recent runs (newest first), with their per-model rows."""
    try:
        conn = _get_conn(db_path)
        with _lock:
            if kind:
                cur = conn.execute(
                    "SELECT id, ts_utc, kind, params_json, seed,"
                    " result_summary_json, git_commit, notes FROM runs"
                    " WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, limit))
            else:
                cur = conn.execute(
                    "SELECT id, ts_utc, kind, params_json, seed,"
                    " result_summary_json, git_commit, notes FROM runs"
                    " ORDER BY id DESC LIMIT ?", (limit,))
            out = []
            for (rid, ts, k, pj, seed, rj, commit, notes) in cur.fetchall():
                models = conn.execute(
                    "SELECT model_id, model_name, accuracy, elo, wins, losses,"
                    " avg_ms, extra_json FROM run_models WHERE run_id=?"
                    " ORDER BY id", (rid,)).fetchall()
                out.append({
                    "id": rid, "ts_utc": ts, "kind": k,
                    "params": json.loads(pj) if pj else {},
                    "seed": seed,
                    "summary": json.loads(rj) if rj else {},
                    "git_commit": commit, "notes": notes,
                    "models": [{
                        "model_id": m[0], "model_name": m[1],
                        "accuracy": m[2], "elo": m[3], "wins": m[4],
                        "losses": m[5], "avg_ms": m[6],
                        "extra": json.loads(m[7]) if m[7] else {},
                    } for m in models],
                })
        for run in out:
            run["rules_era"] = rules_era(run["git_commit"], run["params"].get("rules_version"))
        return out
    except Exception as e:
        try:
            game_logger.warning("eval_store_read_failed", error=str(e))
        except Exception:
            pass
        return []


def get_run(run_id: int, db_path: Optional[str] = None) -> Optional[dict]:
    """One full run (same shape as list_runs entries, single item)."""
    try:
        conn = _get_conn(db_path)
        with _lock:
            cur = conn.execute(
                "SELECT id, ts_utc, kind, params_json, seed,"
                " result_summary_json, git_commit, notes FROM runs WHERE id=?",
                (run_id,))
            row = cur.fetchone()
            if not row:
                return None
            models = conn.execute(
                "SELECT model_id, model_name, accuracy, elo, wins, losses,"
                " avg_ms, extra_json FROM run_models WHERE run_id=? ORDER BY id",
                (run_id,)).fetchall()
        return {
            "id": row[0], "ts_utc": row[1], "kind": row[2],
            "params": json.loads(row[3]) if row[3] else {},
            "seed": row[4],
            "summary": json.loads(row[5]) if row[5] else {},
            "git_commit": row[6], "notes": row[7],
            "rules_era": rules_era(row[6], (json.loads(row[3]) if row[3] else {}).get("rules_version")),
            "models": [{
                "model_id": m[0], "model_name": m[1], "accuracy": m[2],
                "elo": m[3], "wins": m[4], "losses": m[5], "avg_ms": m[6],
                "extra": json.loads(m[7]) if m[7] else {},
            } for m in models],
        }
    except Exception as e:
        try:
            game_logger.warning("eval_store_read_failed", error=str(e))
        except Exception:
            pass
        return None


def get_baseline(kind: str = "regression",
                 db_path: Optional[str] = None) -> Optional[dict]:
    """The most recent run explicitly saved as a baseline (notes=baseline:)."""
    try:
        conn = _get_conn(db_path)
        with _lock:
            cur = conn.execute(
                "SELECT id FROM runs WHERE kind=? AND notes LIKE 'baseline:%'"
                " ORDER BY id DESC LIMIT 1", (kind,))
            row = cur.fetchone()
        return get_run(row[0], db_path) if row else None
    except Exception as e:
        try:
            game_logger.warning("eval_store_read_failed", error=str(e))
        except Exception:
            pass
        return None


# ------------------------------------------------------------------
# Benchmark charts — read-only aggregation over the persisted history
# ------------------------------------------------------------------

_BENCH_SCAN_MAX = 2000      # hard cap on rows scanned per request

CURRENT_RULES_VERSION = "sequences-bombs-20261015"
RULES_FIX_COMMIT = "67eec29"
RULES_ERA_NOTE = "按规则版本分别汇总；历史记录依据 Git 提交分类，无法确认的独立显示。"


@lru_cache(maxsize=512)
def rules_era(git_commit: Optional[str], explicit: Optional[str] = None) -> str:
    """Never infer rule identity from wall-clock dates or current HEAD."""
    if explicit:
        return "current" if explicit == CURRENT_RULES_VERSION else str(explicit)
    if not git_commit or not re.fullmatch(r"[0-9a-fA-F]{7,40}", git_commit):
        return "unknown"
    import subprocess
    root = os.path.dirname(_DEFAULT_DB).rsplit(os.sep, 1)[0]
    try:
        def ancestor(a, b):
            return subprocess.run(["git", "merge-base", "--is-ancestor", a, b],
                                  cwd=root, capture_output=True, timeout=5).returncode
        if ancestor(RULES_FIX_COMMIT, git_commit) == 0:
            return "current"
        if ancestor(git_commit, RULES_FIX_COMMIT) == 0:
            return "pre-fix"
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"

_UNKNOWN_SAMPLES = 5        # malformed rows echoed back (rest only counted)


def _load_json_obj(raw) -> Optional[dict]:
    """Tolerant JSON-object load; None when the row is not a usable object."""
    if raw is None or raw == "":
        return {}
    try:
        val = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return val if isinstance(val, dict) else None


def _as_int(v) -> Optional[int]:
    """Numeric coercion that never raises (garbage/bools -> None)."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else None
    if isinstance(v, str):
        try:
            return int(v.strip())
        except ValueError:
            return None
    return None


def _as_float(v) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, str):
        try:
            v = float(v.strip())
        except ValueError:
            return None
    if isinstance(v, (int, float)):
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    return None


def _model_label(profile) -> Optional[str]:
    """Display label for a model profile dict (or a bare id string).

    A bot opponent is stored as ``{"id": "danlm-bot", "bot": "fin-njupt-..."}``.
    Labelling it by the bare id collapses EVERY bot into one "danlm-bot" row in
    the benchmark charts, which silently merged njupt, egg-pancake and friends
    into a single opponent. The bot name is therefore part of the label, so the
    history already in the store separates per bot without any migration (the
    summary is derived from the stored profile dicts on every read).
    """
    if isinstance(profile, str):
        return profile.strip() or None
    if not isinstance(profile, dict):
        return None
    from ..ai.llm.identity import profile_identity
    identity = profile_identity(profile)
    if identity:
        return identity
    base = None
    for key in ("label", "model_name", "name", "id", "model"):
        v = profile.get(key)
        if isinstance(v, str) and v.strip():
            base = v.strip()
            break
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            base = str(v)
            break
    bot = profile.get("bot")
    if isinstance(bot, str) and bot.strip():
        bot = bot.strip()
        if base is None:
            return bot
        # Older runs stored the bot inside the label already ("danlm:fin-caiji"),
        # so appending blindly produced "danlm:fin-caiji:fin-caiji".
        return base if bot in base else f"{base}:{bot}"
    return base


def _stage_tag(params: dict) -> Optional[str]:
    """Optional stage/tag recorded in a run's params (chart x-axis label)."""
    for key in ("stage", "tag", "phase", "milestone"):
        v = params.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _warn(event: str, error) -> None:
    try:
        game_logger.warning(event, error=str(error))
    except Exception:
        pass


def benchmark_summary(limit: int = 200,
                      db_path: Optional[str] = None, era: str = "current") -> dict:
    """Chart-ready aggregation of the persisted history (READ-ONLY).

    Buckets the stored runs into three series:

      - ``ladder``   — per model label: wins / losses / total games, win rate
                       with a Wilson 95% CI (**fractions**, not percent), plus
                       the scenario accuracy when the model was benchmarked;
      - ``matchups`` — per (A, B) label pair: games, wins per side, A's win
                       rate + Wilson CI, the stored base seeds and newest ts;
      - ``timeline`` — chronological one-entry-per-run progress (best win rate
                       of that run; best accuracy percent for benchmark runs).

    Malformed rows are *counted* in ``unknown`` (broken JSON, unusable match /
    model rows) instead of being silently dropped. Never writes and never
    raises: an absent or empty DB yields empty arrays.

    Judgement notes: labels prefer an explicit ``label`` and fall back to the
    model id; matchups are canonicalised per pair (alphabetical) so the same
    two models always land in one row; ``seeds`` are the base seeds stored in
    params (per-game seeds are not persisted by the store).
    """
    summary = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "runs_scanned": 0,
        "empty": True,
        "ladder": [],
        "matchups": [],
        "timeline": [],
        "decision": [],
        "rules_era": era,
        "available_eras": {},
        "rules_era_note": RULES_ERA_NOTE,
        "unknown": {"total": 0, "runs": 0, "match_rows": 0, "model_rows": 0,
                    "samples": []},
    }
    try:
        scan = max(1, min(int(limit), _BENCH_SCAN_MAX))
    except (TypeError, ValueError):
        scan = 200
    try:
        conn = _get_conn(db_path)
        with _lock:
            rows = conn.execute(
                "SELECT id, ts_utc, kind, params_json, seed, result_summary_json, git_commit"
                " FROM runs ORDER BY id DESC LIMIT ?", (scan,)).fetchall()
    except Exception as e:
        _warn("eval_store_read_failed", e)
        return summary

    # Imported lazily: the store module stays free of eval-layer imports at
    # module load (evaluation code imports the store, not the other way round).
    from .metrics import wilson_interval

    summary["runs_scanned"] = len(rows)
    summary["empty"] = not rows
    unknown = summary["unknown"]
    ladder: dict = {}
    matchups: dict = {}
    timeline: List[dict] = []
    decision: List[dict] = []
    summary["decision"] = decision

    def bump(bucket: str, run_id, reason: str):
        unknown[bucket] = unknown.get(bucket, 0) + 1
        unknown["total"] += 1
        if len(unknown["samples"]) < _UNKNOWN_SAMPLES:
            unknown["samples"].append({"run_id": run_id, "reason": reason})

    def acc(label: str) -> dict:
        ent = ladder.get(label)
        if ent is None:
            ent = ladder[label] = {"wins": 0, "losses": 0, "matches": 0,
                                   "benchmarks": 0, "correct": 0, "scenarios": 0,
                                   "acc_vals": []}
        return ent

    def apply_match(result: dict, params: dict, run_id, ts_utc,
                    base_seed) -> Optional[float]:
        """Fold one match result into ladder + matchups -> best win rate."""
        la = _model_label(result.get("a")) or _model_label(params.get("a"))
        lb = _model_label(result.get("b")) or _model_label(params.get("b"))
        aw = _as_int(result.get("a_wins"))
        bw = _as_int(result.get("b_wins"))
        if not la or not lb or aw is None or bw is None or \
                aw < 0 or bw < 0 or (aw + bw) <= 0:
            bump("match_rows", run_id, "对阵行缺少可用标签或胜负局数")
            return None
        games = aw + bw
        ea = acc(la)
        ea["wins"] += aw
        ea["losses"] += bw
        ea["matches"] += 1
        eb = acc(lb)
        eb["wins"] += bw
        eb["losses"] += aw
        eb["matches"] += 1
        # Canonical pair order (alphabetical) keeps one row per matchup.
        first, second = min(la, lb), max(la, lb)
        flipped = (la, lb) != (first, second)
        key = (first, second)
        mu = matchups.get(key)
        if mu is None:
            mu = matchups[key] = {"a": first, "b": second, "a_wins": 0,
                                  "b_wins": 0, "games": 0, "seeds": [],
                                  "n_runs": 0, "reoriented": 0,
                                  "last_ts_utc": None, "eras": set()}
        mu["a_wins"] += bw if flipped else aw
        mu["b_wins"] += aw if flipped else bw
        mu["games"] += games
        mu["n_runs"] += 1
        mu["eras"].add(era)
        if flipped:
            mu["reoriented"] += 1
        if base_seed is not None and base_seed not in mu["seeds"]:
            mu["seeds"].append(base_seed)
        if ts_utc and (mu["last_ts_utc"] is None or ts_utc > mu["last_ts_utc"]):
            mu["last_ts_utc"] = ts_utc
        return max(aw, bw) / games

    def apply_benchmark(entries, run_id) -> Optional[float]:
        """Fold a benchmark summary list into ladder accuracy -> best accuracy."""
        if not isinstance(entries, list):
            bump("runs", run_id, "基准摘要不是列表")
            return None
        best = None
        for row in entries:
            if not isinstance(row, dict):
                bump("model_rows", run_id, "基准行不是对象")
                continue
            label = _model_label(row)
            correct = _as_int(row.get("correct"))
            total = _as_int(row.get("total"))
            accuracy = _as_float(row.get("accuracy"))
            if not label or (correct is None and accuracy is None):
                bump("model_rows", run_id, "基准行缺少模型标签或准确率")
                continue
            ent = acc(label)
            ent["benchmarks"] += 1
            if correct is not None and total:
                ent["correct"] += correct
                ent["scenarios"] += total
                if accuracy is None:
                    accuracy = 100.0 * correct / total
            elif accuracy is not None:
                ent["acc_vals"].append(accuracy)
            if accuracy is not None:
                best = accuracy if best is None else max(best, accuracy)
        return best

    for run_id, ts_utc, kind, params_raw, seed_col, result_raw, commit in rows:
        params = _load_json_obj(params_raw)
        result = _load_json_obj(result_raw)
        if params is None or result is None:
            bump("runs", run_id, "params_json / result_summary_json 不是合法 JSON 对象")
            continue
        run_era = rules_era(commit, params.get("rules_version"))
        counts = summary["available_eras"]
        counts[run_era] = counts.get(run_era, 0) + 1
        if run_era != era:
            continue
        base_seed = _as_int(params.get("seed"))
        if base_seed is None:
            base_seed = _as_int(seed_col)
        best_wr = None
        best_acc = None

        if kind == "match":
            best_wr = apply_match(result, params, run_id, ts_utc, base_seed)
        elif kind == "round_robin":
            ranking = result.get("ranking")
            if ranking is not None and not isinstance(ranking, list):
                bump("runs", run_id, "循环赛摘要的 ranking 不是列表")
            for ent in (ranking if isinstance(ranking, list) else []):
                if not isinstance(ent, dict):
                    bump("model_rows", run_id, "排名行不是对象")
                    continue
                label = _model_label(ent.get("model")) or _model_label(ent)
                wins = _as_int(ent.get("wins"))
                losses = _as_int(ent.get("losses"))
                if not label or wins is None or losses is None or \
                        wins < 0 or losses < 0:
                    bump("model_rows", run_id, "排名行缺少模型标签或胜负")
                    continue
                ent_acc = acc(label)
                ent_acc["wins"] += wins
                ent_acc["losses"] += losses
                ent_acc["matches"] += 1
                if wins + losses:
                    wr = wins / (wins + losses)
                    best_wr = wr if best_wr is None else max(best_wr, wr)
        elif kind == "benchmark":
            entries = result.get("summary")
            if entries is not None:
                best_acc = apply_benchmark(entries, run_id)
        elif kind == "regression":
            # The regression suite persists its nested suite results; fold them
            # in so regression history also feeds the charts.
            bench = result.get("benchmark")
            if isinstance(bench, dict) and bench.get("summary") is not None:
                best_acc = apply_benchmark(bench.get("summary"), run_id)
            match = result.get("match")
            if isinstance(match, dict):
                best_wr = apply_match(match, params, run_id, ts_utc, base_seed)
        elif kind == "tuner":
            # Tuner games are candidate-vs-reference (the candidate is not a
            # named model), so only the timeline uses them.
            best = result.get("best")
            if isinstance(best, dict):
                best_wr = _as_float(best.get("win_rate"))
        elif kind == "decision_bench":
            # Decision-level benchmarks (tools/bench_decision_regret.py,
            # tools/bench_midgame.py) score DECISIONS, not games: their
            # metrics are regret / top-1 / level-swing. They must not enter
            # the game ladder (they have no wins or losses), so they get
            # their own series; the timeline still gets their best win rate
            # when the benchmark reports one.
            bench = result.get("benchmark")
            configs = result.get("configs")
            if isinstance(configs, dict):
                for label, ent in configs.items():
                    if not isinstance(ent, dict):
                        continue
                    n = _as_int(ent.get("n"))
                    if not n:
                        continue
                    wr = _as_float(ent.get("mean_win_rate"))
                    decision.append({
                        "ts_utc": ts_utc,
                        "run_id": run_id,
                        "benchmark": bench or "unknown",
                        "stage": _stage_tag(params),
                        "config": _model_label(label),
                        "n": n,
                        "mean_regret": _as_float(ent.get("mean_regret")
                                                 if ent.get("mean_regret")
                                                 is not None
                                                 else ent.get("mean_value_regret")),
                        "top1_rate": _as_float(ent.get("top1_rate")),
                        "mean_win_rate": wr,
                        "mean_value": _as_float(ent.get("mean_value")),
                    })
                    if wr is not None:
                        best_wr = wr if best_wr is None else max(best_wr, wr)

        timeline.append({
            "id": run_id,
            "ts_utc": ts_utc,
            "kind": kind,
            "stage": _stage_tag(params),
            "rules_era": run_era,
            "best_win_rate": round(best_wr, 4) if best_wr is not None else None,
            "best_accuracy": round(best_acc, 1) if best_acc is not None else None,
        })

    for label, ent in ladder.items():
        games = ent["wins"] + ent["losses"]
        if games:
            win_rate = round(ent["wins"] / games, 4)
            lo, hi = wilson_interval(ent["wins"], games)
            ci_low, ci_high = round(lo, 4), round(hi, 4)
        else:
            win_rate = ci_low = ci_high = None
        if ent["scenarios"]:
            accuracy = round(100.0 * ent["correct"] / ent["scenarios"], 1)
        elif ent["acc_vals"]:
            accuracy = round(sum(ent["acc_vals"]) / len(ent["acc_vals"]), 1)
        else:
            accuracy = None
        summary["ladder"].append({
            "label": label,
            "wins": ent["wins"], "losses": ent["losses"], "total": games,
            "win_rate": win_rate, "ci_low": ci_low, "ci_high": ci_high,
            "accuracy": accuracy,
            "accuracy_samples": ent["scenarios"] or len(ent["acc_vals"]) or None,
            "matches": ent["matches"], "benchmarks": ent["benchmarks"],
        })
    # Win-rate bearing models first (descending), accuracy-only models last.
    summary["ladder"].sort(key=lambda m: (m["win_rate"] is None,
                                         -(m["win_rate"] or 0.0),
                                         -m["total"], m["label"]))

    for mu in matchups.values():
        games = mu["games"]
        if games:
            lo, hi = wilson_interval(mu["a_wins"], games)
            a_win_rate = round(mu["a_wins"] / games, 4)
            ci_low, ci_high = round(lo, 4), round(hi, 4)
        else:
            a_win_rate = ci_low = ci_high = None
        summary["matchups"].append({
            "a": mu["a"], "b": mu["b"],
            "a_wins": mu["a_wins"], "b_wins": mu["b_wins"], "games": games,
            "a_win_rate": a_win_rate, "ci_low": ci_low, "ci_high": ci_high,
            "seeds": sorted(mu["seeds"]),
            "n_runs": mu["n_runs"], "reoriented": mu["reoriented"],
            "last_ts_utc": mu["last_ts_utc"],
            "eras": sorted(e for e in mu["eras"] if e and e != "unknown"),
        })
    summary["matchups"].sort(key=lambda m: (m["a"], m["b"]))
    timeline.reverse()   # rows arrive newest-first; charts need chronological
    summary["timeline"] = timeline
    return summary


def save_baseline(run_id: int, kind: str = "regression",
                  db_path: Optional[str] = None) -> bool:
    """Mark an existing run as the baseline (notes prefix 'baseline:')."""
    try:
        conn = _get_conn(db_path)
        with _lock:
            cur = conn.execute("SELECT kind FROM runs WHERE id=?", (run_id,))
            row = cur.fetchone()
            if not row:
                return False
            conn.execute("UPDATE runs SET notes=? WHERE id=?",
                         (f"baseline:{kind}", run_id))
            conn.commit()
        return True
    except Exception as e:
        try:
            game_logger.warning("eval_store_failed", error=str(e))
        except Exception:
            pass
        return False
