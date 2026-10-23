"""Tests for the Eval Lab framework (elo, metrics, scenario bank, self-play)."""

import pytest

from guandan.eval.elo import expected_score, update as elo_update
from guandan.eval.metrics import (
    wilson_interval, is_correct, agreement_rate,
)
from guandan.eval.scenario_bank import (
    load_curated_scenarios, grade_difficulty, ScenarioBank,
    generate_synthetic_scenarios,
)
from guandan.eval.selfplay import build_player_agent, run_match
from guandan.arena.scenarios import Scenario


# ==================================================================
# Elo
# ==================================================================

class TestElo:
    def test_expected_equal(self):
        assert expected_score(1500, 1500) == pytest.approx(0.5)

    def test_expected_favorite(self):
        assert expected_score(1600, 1400) > 0.5
        assert expected_score(1400, 1600) < 0.5

    def test_update_win_lose_symmetric(self):
        ra = elo_update(1500, 1500, 1.0)
        rb = elo_update(1500, 1500, 0.0)
        assert ra > 1500 > rb
        assert ra - 1500 == pytest.approx(1500 - rb)


# ==================================================================
# Metrics
# ==================================================================

class TestMetrics:
    def test_wilson_bounds(self):
        low, high = wilson_interval(5, 10)
        assert 0 < low < 0.5 < high < 1

    def test_wilson_zero_n(self):
        assert wilson_interval(0, 0) == (0.0, 0.0)

    def test_is_correct_rank_based(self):
        # Pair of 8s (ids 6,19) matches expected pair of 8s (ids 32,45) by rank
        assert is_correct([6, 19], [32, 45], expected_pass=False, pass_chosen=False)
        assert not is_correct([6, 14], [32, 45], expected_pass=False, pass_chosen=False)

    def test_is_correct_pass(self):
        assert is_correct([], None, expected_pass=True, pass_chosen=True)
        assert not is_correct([], None, expected_pass=True, pass_chosen=False)

    def test_agreement(self):
        assert agreement_rate(['a', 'a', 'b']) == pytest.approx(2 / 3)
        assert agreement_rate([]) == 0.0


# ==================================================================
# Scenario bank
# ==================================================================

class TestScenarioBank:
    def test_curated_loaded(self):
        scenarios = load_curated_scenarios()
        assert len(scenarios) >= 12
        assert all(s.source == "curated" for s in scenarios)

    def test_grade_difficulty(self):
        graded = grade_difficulty({"a": 0.9, "b": 0.5, "c": 0.1})
        assert graded == {"a": "easy", "b": "medium", "c": "hard"}

    def test_bank_add_and_filter(self, tmp_path, monkeypatch):
        # Isolated bank file: a leftover from another session must not make
        # the synthetic id "x" look pre-existing.
        monkeypatch.setenv("GUANDAN_SCENARIO_BANK",
                           str(tmp_path / "bank_filter_test.json"))
        bank = ScenarioBank()
        s = Scenario(id="x", name="X", category="endgame", description="",
                     hand=[1], source="synthetic", ground_truth="exact")
        bank.add([s])
        assert bank.get("x") is s
        assert len(bank.filter(source="synthetic")) == 1
        assert len(bank.filter(source="curated")) == 0

    def test_synthetic_generation(self):
        scenarios = generate_synthetic_scenarios(
            n=2, max_cards_per_player=4, seed=0, time_limit_ms=3000)
        assert len(scenarios) >= 1
        for s in scenarios:
            assert s.source == "synthetic"
            assert s.ground_truth == "exact"
            assert s.expected_play is not None
            # expected_play must reference cards in the hand
            assert set(s.expected_play).issubset(set(s.hand))


# ==================================================================
# Self-play
# ==================================================================

class TestSelfPlay:
    def test_build_player_agent_blind(self):
        from guandan.ai.agent import BlindAgent
        agent = build_player_agent({"id": "blind"})
        assert isinstance(agent, BlindAgent)
        assert hasattr(agent, "choose_play")

    def test_build_player_agent_mc(self):
        from guandan.ai.mc_decider import MCDecider
        agent = build_player_agent({"id": "mc", "num_samples": 10, "time_limit_ms": 1000})
        assert isinstance(agent, MCDecider)

    def test_run_match_records_config_and_seed(self):
        m = run_match({"id": "blind"}, {"id": "blind"}, n_games=1, base_seed=0)
        assert m.n_games == 1
        assert m.a_wins + m.b_wins == 1
        assert len(m.games) == 1
        assert m.games[0].seed == 0
        d = m.to_dict()
        # honest parameter recording: configs embedded in the result
        assert d["a"] == {"id": "blind"}
        assert d["b"] == {"id": "blind"}
        assert d["n_games"] == 1


# ==================================================================
# Progress callbacks
# ==================================================================

class TestProgressCallbacks:
    def test_run_match_progress(self):
        from guandan.eval.selfplay import run_match
        calls = []

        def cb(done, total, msg):
            calls.append((done, total))

        run_match({"id": "blind"}, {"id": "blind"}, n_games=2, base_seed=0, progress_cb=cb)
        # Move-based progress: many callbacks, monotonic 'done', final one complete
        assert len(calls) >= 2
        dones = [d for d, _ in calls]
        assert dones == sorted(dones)
        assert all(total == dones[-1] for _, total in calls)
        assert calls[-1][0] == calls[-1][1]  # final callback reports completion

    def test_run_match_live_cb(self):
        from guandan.eval.selfplay import run_match
        details = []

        def live(detail):
            details.append(detail)

        run_match({"id": "blind"}, {"id": "blind"}, n_games=1, base_seed=0, live_cb=live)
        assert len(details) >= 10  # a full game is many moves
        d = details[-1]
        # Dashboard keys present
        for key in ("game", "n_games", "move", "trick", "hand_sizes",
                    "last_player", "last_action", "last_combo_type",
                    "last_move_ms", "avg_move_ms", "moves_per_sec",
                    "think_ms", "move_ms_hist", "scores"):
            assert key in d, f"missing key: {key}"
        assert len(d["hand_sizes"]) == 4
        assert d["last_action"] in ("play", "pass")
        assert d["think_ms"][0] >= 0 and d["think_ms"][1] >= 0
        assert len(d["move_ms_hist"]) <= 60  # sparkline window is bounded
        # During the last live callback the game hasn't been patched yet → the
        # in-progress placeholder (-2); completed games carry 0/1/-1.
        assert all(s in (-2, -1, 0, 1) for s in d["scores"])
        # hand_sizes sum decreases over the game (cards leave hands)
        first = details[0]
        assert sum(first["hand_sizes"]) >= sum(d["hand_sizes"])

    def test_round_robin_progress_passthrough(self):
        from guandan.eval.selfplay import run_round_robin
        calls = []
        run_round_robin([{"id": "blind"}, {"id": "blind"}], n_games=1,
                        base_seed=0, progress_cb=lambda d, t, m: calls.append(d))
        # Sub-match move progress folds into pair slices → more than 1 call per pair
        assert len(calls) > 1
        assert calls[-1] == 1  # final: pair 1 of 1 complete (done == n_pairs)

    def test_game_on_move_signature(self):
        """Game.on_move receives (game, player:int, combo|None)."""
        from guandan.game import Game
        from guandan.eval.selfplay import build_player_agent
        seen = []

        def cb(game, player, combo):
            seen.append((player, combo))
            if len(seen) >= 3:
                raise KeyboardInterrupt  # stop the game early

        agents = [build_player_agent({"id": "blind"}) for _ in range(4)]
        game = Game(agents, level=2, on_move=cb)
        try:
            game.play_game()
        except KeyboardInterrupt:
            pass
        assert len(seen) >= 3
        for player, combo in seen:
            assert isinstance(player, int) and 0 <= player <= 3
            assert combo is None or hasattr(combo, "combo_type")

    def test_benchmark_progress(self):
        from guandan.eval.eval_api import run_scenario_benchmark
        from guandan.eval.scenario_bank import load_curated_scenarios
        scenarios = load_curated_scenarios()[:3]
        calls = []

        def cb(done, total, msg):
            calls.append((done, total))

        run_scenario_benchmark(scenarios, [{"id": "blind"}], progress_cb=cb)
        assert calls == [(1, 3), (2, 3), (3, 3)]

    def test_generate_progress(self):
        from guandan.eval.scenario_bank import generate_synthetic_scenarios
        called = []

        def cb(done, total, msg):
            called.append((done, total))

        generate_synthetic_scenarios(n=2, max_cards_per_player=4, seed=0,
                                     time_limit_ms=2000, progress_cb=cb)
        assert len(called) >= 1
        assert all(total == 2 for _, total in called)


# ==================================================================
# ISMCTS regression — backpropagation perspective fix
# ==================================================================

class TestISMCTSBackprop:
    def test_single_reward_backprop(self):
        """The previous bug credited a child from the NEXT player's perspective,
        inverting win rates at odd depths. The fix propagates one reward
        (root player won?) to every node on the path."""
        from guandan.ai.ismcts import ISMCTSDecider, _Node

        decider = ISMCTSDecider(max_iterations=1, time_limit_ms=1)
        root = _Node(None, 0, None, 1.4)
        child = _Node(None, 0, None, 1.4)
        child.parent = root

        decider._backpropagate(child, True, 0)

        assert child.visits == 1 and child.wins == 1
        assert root.visits == 1 and root.wins == 1


# ==================================================================
# Benchmark charts API — GET /api/eval/benchmark/summary
# ==================================================================

class TestBenchmarkChartsAPI:
    """Read-only chart aggregation over the persisted history.

    Exercised through the Flask test client with the store pointed at a temp
    DB (same isolation as tests/test_eval_history_api.py).
    """

    @pytest.fixture()
    def chart_env(self, tmp_path):
        from guandan.eval import store
        from guandan.ui.web.app import app
        db_path = str(tmp_path / "bench_charts.db")
        store.reset_for_tests(db_path)
        app.config["TESTING"] = True
        with app.test_client() as c:
            yield c, db_path
        store.reset_for_tests()

    def test_empty_db_returns_empty_series(self, chart_env):
        client, _ = chart_env
        r = client.get("/api/eval/benchmark/summary")
        assert r.status_code == 200
        d = r.get_json()
        assert d["ladder"] == [] and d["matchups"] == [] and d["timeline"] == []
        assert d["runs_scanned"] == 0 and d["empty"] is True
        assert d["unknown"]["total"] == 0
        # garbage limit must not 500 (clamped to the default scan window)
        assert client.get("/api/eval/benchmark/summary?limit=abc").status_code == 200

    def test_decision_bench_runs_get_their_own_series(self, chart_env):
        """Decision-level benchmarks have no wins/losses, so they must not
        enter the game ladder - but they must be visible in the chart."""
        client, _ = chart_env
        from guandan.eval import store
        store.store_run(
            "decision_bench",
            {"benchmark": "endgame_exact", "baseline": "blind",
             "stage": "decision-level"},
            {"benchmark": "endgame_exact", "baseline": "blind",
             "n_points": 200,
             "configs": {
                 "blind": {"n": 200, "mean_regret": 1.065, "top1_rate": 0.745},
                 "mc-topn": {"n": 200, "mean_regret": 1.255,
                             "top1_rate": 0.695, "mean_win_rate": 0.58},
             }},
            notes="test decision bench")
        store.store_run(
            "decision_bench",
            {"benchmark": "midgame_shared_pool", "baseline": "mc-binary"},
            {"benchmark": "midgame_shared_pool", "baseline": "mc-binary",
             "n_points": 48,
             "configs": {"mc-binary": {"n": 48, "mean_value": 0.1201,
                                       "mean_value_regret": 0.0237,
                                       "mean_win_rate": 0.5791}}},
            notes="test midgame bench")
        d = client.get("/api/eval/benchmark/summary").get_json()
        assert len(d["decision"]) == 3, d["decision"]
        by_bench = {}
        for row in d["decision"]:
            by_bench.setdefault(row["benchmark"], {})[row["config"]] = row
        assert by_bench["endgame_exact"]["blind"]["mean_regret"] == 1.065
        assert by_bench["endgame_exact"]["blind"]["top1_rate"] == 0.745
        assert by_bench["endgame_exact"]["mc-topn"]["mean_win_rate"] == 0.58
        # midgame rows report mean_value_regret under the same key
        mg = by_bench["midgame_shared_pool"]["mc-binary"]
        assert mg["mean_regret"] == 0.0237 and mg["mean_value"] == 0.1201
        # no ladder pollution, but the timeline carries the runs
        assert all(e["label"] not in ("blind", "mc-topn", "mc-binary")
                   for e in d["ladder"])
        assert sum(1 for t in d["timeline"]
                   if t["kind"] == "decision_bench") == 2
        assert d["unknown"]["total"] == 0

    def test_seeded_match_run_ladder_and_matchup(self, chart_env):
        client, _ = chart_env
        from guandan.eval import store
        match = {"a": {"id": "blind", "label": "Blind"},
                 "b": {"id": "mc", "label": "MC"},
                 "n_games": 20, "a_wins": 15, "b_wins": 5, "errors": 0,
                 "elapsed_s": 1.5}
        run_id = store.store_run(
            "match", {"a": match["a"], "b": match["b"], "n_games": 20, "seed": 4242},
            match, seed=4242)
        assert run_id

        d = client.get("/api/eval/benchmark/summary").get_json()
        ladder = {m["label"]: m for m in d["ladder"]}
        assert ladder["Blind"]["wins"] == 15 and ladder["Blind"]["losses"] == 5
        assert ladder["Blind"]["total"] == 20
        assert ladder["Blind"]["win_rate"] == pytest.approx(0.75)
        lo, hi = wilson_interval(15, 20)
        assert ladder["Blind"]["ci_low"] == pytest.approx(round(lo, 4))
        assert ladder["Blind"]["ci_high"] == pytest.approx(round(hi, 4))
        assert ladder["MC"]["wins"] == 5 and ladder["MC"]["losses"] == 15
        assert ladder["MC"]["win_rate"] == pytest.approx(0.25)
        assert d["ladder"][0]["label"] == "Blind"   # ordered by win rate

        assert len(d["matchups"]) == 1
        mu = d["matchups"][0]
        assert (mu["a"], mu["b"]) == ("Blind", "MC")   # canonical order
        assert (mu["a_wins"], mu["b_wins"], mu["games"]) == (15, 5, 20)
        assert mu["a_win_rate"] == pytest.approx(0.75)
        assert mu["ci_low"] == pytest.approx(round(lo, 4))
        assert mu["ci_high"] == pytest.approx(round(hi, 4))
        assert mu["seeds"] == [4242]
        assert mu["n_runs"] == 1 and mu["reoriented"] == 0
        assert mu["last_ts_utc"]

        assert [t["id"] for t in d["timeline"]] == [run_id]
        assert d["timeline"][0]["kind"] == "match"
        assert d["timeline"][0]["best_win_rate"] == pytest.approx(0.75)
        assert d["unknown"]["total"] == 0

    def test_matchup_orientation_is_canonical(self, chart_env):
        client, _ = chart_env
        from guandan.eval import store
        first = {"a": {"id": "blind", "label": "Blind"},
                 "b": {"id": "mc", "label": "MC"},
                 "n_games": 20, "a_wins": 15, "b_wins": 5, "errors": 0}
        # Second run stores the same pair with the sides swapped.
        second = {"a": {"id": "mc", "label": "MC"},
                  "b": {"id": "blind", "label": "Blind"},
                  "n_games": 4, "a_wins": 3, "b_wins": 1, "errors": 0}
        store.store_run("match", {"a": first["a"], "b": first["b"], "seed": 1},
                        first, seed=1)
        store.store_run("match", {"a": second["a"], "b": second["b"], "seed": 2},
                        second, seed=2)

        d = client.get("/api/eval/benchmark/summary").get_json()
        assert len(d["matchups"]) == 1
        mu = d["matchups"][0]
        assert (mu["a"], mu["b"]) == ("Blind", "MC")
        assert (mu["a_wins"], mu["b_wins"], mu["games"]) == (16, 8, 24)
        assert mu["seeds"] == [1, 2] and mu["n_runs"] == 2 and mu["reoriented"] == 1
        ladder = {m["label"]: m for m in d["ladder"]}
        assert ladder["Blind"]["wins"] == 16 and ladder["Blind"]["losses"] == 8
        assert ladder["MC"]["wins"] == 8 and ladder["MC"]["losses"] == 16

    def test_malformed_rows_counted_as_unknown(self, chart_env):
        client, db_path = chart_env
        # Bootstrap the schema with one (empty) request, then write broken rows
        # straight into SQLite — store_run only ever writes valid JSON.
        assert client.get("/api/eval/benchmark/summary?era=unknown").status_code == 200
        import sqlite3
        conn = sqlite3.connect(db_path)
        conn.executemany(
            "INSERT INTO runs(ts_utc, epoch_s, kind, params_json, seed,"
            " result_summary_json, git_commit, notes) VALUES (?,?,?,?,?,?,?,?)",
            [
                # 1) params_json is not JSON at all
                ("2025-01-01 00:00:00", 1.0, "match", "{not json", None,
                 '{"a": {"label": "Blind"}, "b": {"label": "MC"},'
                 ' "a_wins": 1, "b_wins": 0}', None, None),
                # 2) summary parses but is not an object
                ("2025-01-01 00:01:00", 2.0, "match",
                 '{"a": {"label": "Blind"}, "b": {"label": "MC"}, "seed": 3}',
                 None, "[]", None, None),
                # 3) labels fine, win counts are garbage
                ("2025-01-01 00:02:00", 3.0, "match",
                 '{"a": {"label": "Blind"}, "b": {"label": "MC"}}', None,
                 '{"a": {"label": "Blind"}, "b": {"label": "MC"},'
                 ' "a_wins": "many", "b_wins": 0}', None, None),
            ])
        conn.commit()
        conn.close()

        d = client.get("/api/eval/benchmark/summary?era=unknown").get_json()
        assert d["runs_scanned"] == 3
        assert d["ladder"] == [] and d["matchups"] == []
        # The two structurally-broken rows are skipped; the parseable-but-
        # unusable one stays visible as a null point instead of vanishing.
        assert len(d["timeline"]) == 1
        assert d["timeline"][0]["kind"] == "match"
        assert d["timeline"][0]["best_win_rate"] is None
        assert d["unknown"]["runs"] == 2    # broken params / broken summary
        assert d["unknown"]["match_rows"] == 1
        assert d["unknown"]["total"] == 3
        assert len(d["unknown"]["samples"]) == 3
        assert all(s["run_id"] and s["reason"] for s in d["unknown"]["samples"])
