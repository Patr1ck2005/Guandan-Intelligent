# AGENTS.md — 掼蛋智能分析引擎 (Guandan Intelligent)

Python-first Guandan card game engine + pluggable AI decision system + Flask web UI.

## Tech Stack

- **Python 3.11+** — core engine, AI, Flask server
- **Flask + Gunicorn** — web server (managed local port 8766)
- **Vanilla JS** — frontend (no framework; ES6 modules in `static/lib/`)
- **pytest** — test suite
- **httpx** — HTTP client for LLM API calls
- **Pydantic 2.13.5** — `/api/v1` contracts; see `docs/ARCHITECTURE.md` §12
- **Playwright** (npm) — e2e UI verification scripts only

## Quick Commands

```bash
pip install -r requirements-dev.txt    # runtime + all test deps
start_web.bat                         # managed local server (http://localhost:8766)
pytest                                  # run all tests
pytest tests/test_llm_agent.py -v      # run LLM-specific tests
```

## Architecture

Current public application: `guandan.service.web:create_app()`. New clients use `/api/v1` and `contracts/openapi.json`; legacy pages remain transitional. Shared domain transitions live in `transitions.py`/`match.py`, with explicit services, resources and bounded scheduling. `PlayerView` contains no full GameState; full-information research must explicitly use `ResearchView`. Database schema 3, snapshot version 1. See architecture §12 for the current contract.

```
Game Engine (game.py)       — round/trick loop, ThreadPoolExecutor timeout
  ├─ GameState (dataclass)  — full snapshot: hands, table, played, finished
  ├─ RulesEngine            — play validation gate
  ├─ tribute.py             — 进贡/还贡/抗贡 (post-round tribute flow)
  ├─ TableState             — per-trick state (current combo, pass count, history)
  └─ ActionLog              — per-round public action memory, passed into PlayerView

AI System (guandan/ai/)     — pluggable via registry + config.json
  sim_core.py            — ★ the ONLY rollout: determinize/apply_action/playout
  unified_scorer.py      — ★ ONE scoring formula + Weights(6) + fixed sub-structures
  params.py              — AIParams = the 6 weight knobs + mechanism/logging
  Layer 0: hand_eval.py, action_log.py   — analysis + opponent tracking
  Layer 1: candidate_enum.py, combo_finder — candidate generation
  Layer 2: unified_scorer.py (views: blind=estimate_rounds / informed=real hands)
  Layer 3: mc_decider.py (flagship, CRN), ismcts.py (variant), agent.py (blind/informed)
  Layer 4: registry.py   — schema + factory (+ arena.js/eval.js UI metadata)
  research/              — archived research (nn_value value net; negative result)
  See docs/ARCHITECTURE.md for the contracts every algorithm must uphold.

Eval Lab (guandan/eval/)    — benchmark / selfplay / Elo / tuner / regression
  eval_api.py               — job API (heartbeat, stall watchdog, detail caps, auto-persist)
  selfplay.py               — matches; max_workers>1 = ProcessPoolExecutor, per-seed deterministic
  store.py                  — SQLite history (data/eval_history.db, WAL)
  regression.py             — standard suite vs saved baseline (±10pp acc / ±15pp win)
  tuner.py                  — Weights random search + refinement, hard budget
  metrics.py, elo.py, scenario_bank.py

LLM Module (guandan/ai/llm/)  — end-to-end LLM-driven decisions
  config.py → transport.py (client.py compatibility) → prompts.py → parser.py → agent.py
  context.py / coach.py → service/coaching.py — frozen PlayerView teaching sessions

Web UI (guandan/ui/web/)
  templates/ + static/ shared with the public service
  app.py / arena_api.py / eval_api.py retained as legacy adapters and test contracts
  templates/ (Jinja2 HTML), static/ (vanilla JS + CSS)
  static/lib/ (api.js — game-page client only), eval.js/eval.css (Eval Lab)

Public service (guandan/service/)
  web:create_app          — current authenticated application factory
  accounts / vault       — invitations, roles, encrypted personal credentials
  storage / billing      — independent SQLite state and atomic call quotas
  rooms / jobs / scheduler — arbitrary human seats, durable commands, fair bounded execution
  analysis / coaching / arena_service / eval_service — owned asynchronous resources
  api_v1 / contracts    — typed wire boundary; OpenAPI and synthetic fixtures in contracts/
  migrations / runtime — explicit schema upgrades and isolated history/cache/scenario resources
```

## Key Conventions

- **Cards**: integer IDs 0–107 (two 54-card decks). `Card.from_id(n)` creates; `Card.display` renders.
- **Immutability**: `Card` and `Combo` use `@dataclass(frozen=True, slots=True)`. `GameState` is a plain (non-frozen) dataclass by convention — treat it as immutable and mutate only via `state_utils` helpers (`clone_state`, `apply_play`, …).
- **Agent interface**: `BaseAgent.choose_play(view: PlayerView) -> List[Card]`. Return `[]` to pass.
- **PlayerView**: filters opponent hands to sizes only — agents never see opponent cards. Samplers derive the opponent set from `view.player_id`; never hardcode seat numbers.
- **Registry pattern**: Add algorithms through `registry.py`; `service/catalog.py` supplies public ranges, defaults and validation. New frontends consume `/api/v1/catalog`. Hardcoded metadata in the transitional arena.js/eval.js remains a legacy compatibility concern only.
- **Config**: legacy research `config.json` is retained. Public preferences, trusted service profiles and encrypted credentials live in the separate application database; never write research configuration from public routes.
- **Logging**: research tools retain `ai_log`; public jobs use allowlisted structured diagnostics. Never log keys, private prompts or hidden hands.
- **Deployment**: one Gunicorn worker with HTTP threads and one bounded CPU process; public production never uses Flask's development server. Rooms persist after every accepted command, but scheduling and coaching are process-local. See docs/ARCHITECTURE.md §12. Registry locking must never be acquired from inside a DB write transaction; room-lock lookup has its own mutex.

## AI Agent Types

See **docs/ARCHITECTURE.md** for the simulation/state contracts, the unified
scoring formula, the 6-knob weight vector, and the checklist for adding an
algorithm.

| Agent | Decider ID | Description |
|-------|-----------|-------------|
| `HeuristicAgent` / `BlindAgent` | `blind` | Unified blind-perspective scoring (fast, no simulation); BlindAgent adds the stochastic rollout-diversity pass |
| `MCDecider` | `mc` | **Flagship**: determinized sampling + CRN paired comparison over candidates |
| `ISMCTSDecider` | `ismcts` | 1-level UCB candidate evaluation; `rollout_depth` uses the heuristic leaf (value net removed) |
| `LLMAgent` | `llm` | B.AI / DeepSeek / custom Chat Completions (candidate or free mode) |
| inner: `fast` / `informed` / `blind` / `round` / `exact` | — | Simulation policies; `exact` = optional endgame minimax |

### LLM Agent Setup

```bash
export BAI_API_KEY="your-key"
# Then select "LLM 大模型" in the frontend config panel for any player.
# New UI default: B.AI / deepseek-v4.1-flash / high / 8192 output tokens.
# Legacy DeepSeek profiles still use DEEPSEEK_API_KEY.
# Without credentials, LLMAgent records a failure and legally falls back.
```

Candidate mode (default): pre-computes legal combos, LLM picks the best index — safe, token-efficient.
Free mode: LLM selects raw card IDs. Both modes and all passes go through RulesEngine.
Each request has a 60-second total budget including at most one transient retry.
Only validated decisions enter the response cache. Unknown price/usage stays unknown.
Game and Arena offer frozen-snapshot coaching; it never applies moves. See docs/ARCHITECTURE.md §10.

## Test Patterns

- `tests/test_core.py` — engine, rules, combos, scoring
- `tests/test_ai.py` — agents, AI decision quality
- `tests/test_llm_agent.py` — LLM config/client/parser/prompts (unit tests, mock HTTP)
- `guandan/arena/scenarios.py` — 12 deduction scenarios for benchmark comparison

Tests use `Card.from_id(n)` to construct hands. Mock external services (HTTP) in LLM tests.

## API Endpoints Summary

The tables below document legacy compatibility routes. Current public entrypoints are
`/api/session`, `/api/rooms`, `/api/rooms/<id>/commands`, `/api/tasks/<id>`,
`/api/preferences`, `/api/credentials/<profile>`, `/api/usage`, and owned coach sessions.
Arena/Eval routes are adapted by `guandan/service/`; Eval and administration require
an administrator. Never expose legacy full-hand debug routes on the public app.

### Game (`app.py`)
| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/`, `/game`, `/arena` | GET | HTML pages |
| `/api/state` | GET | Current game state |
| `/api/play` | POST | Human plays cards |
| `/api/pass` | POST | Human passes |
| `/api/start_game`, `/api/new_game` | POST | Game lifecycle |
| `/api/new_round` | POST | Start next round |
| `/api/tribute_return` | POST | Human 还贡 (return one card to the tribute payer) |
| `/api/hint` | GET | Quick play suggestion |
| `/api/suggest` | GET | Full AI suggestion with win rates |
| `/api/evaluate` | POST | MC evaluation of selected cards |
| `/api/debug` | GET | Full hand info (debug mode) |
| `/api/ai_log` | GET | AI decision log entries |
| `/api/config` | GET/POST | Read/save AI configuration |
| `/api/auto_play` | POST | Toggle auto-play mode |

### Arena (`arena_api.py`)
| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/arena/models` | GET | Available AI models schema |
| `/api/arena/scenarios` | GET | List scenarios by category |
| `/api/arena/scenarios/<id>` | GET | Scenario detail |
| `/api/arena/scenarios/<id>/perspectives` | GET | 4-player perspectives |
| `/api/arena/analyze/scenario` | POST | Run models on scenario |
| `/api/arena/benchmark` | POST | Batch benchmark across scenarios |
| `/api/arena/sim/init` | POST | Init simulator from scenario |
| `/api/arena/sim/init_custom` | POST | Init from custom hands |
| `/api/arena/sim/state` | POST | Get simulator state |
| `/api/arena/sim/step` | POST | Execute one step |
| `/api/arena/sim/analyze` | POST | Analyze current sim state |
| `/api/arena/check_combo` | POST | Validate card combination |

### Eval Lab (`eval_api.py`)
| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/api/eval/scenarios` | GET | Scenario bank (filterable) |
| `/api/eval/scenarios/generate` | POST | Generate synthetic scenarios (exact-solver labels) |
| `/api/eval/benchmark` | POST | Scenario benchmark (Wilson 95% CI in summary) |
| `/api/eval/match` | POST | Self-play match (`max_workers>1` = multiprocess) |
| `/api/eval/round_robin` | POST | Round-robin with Elo |
| `/api/eval/jobs/<id>` | GET | Job status (heartbeat/stall watchdog/detail caps) |
| `/api/eval/jobs/<id>/cancel` | POST | Cancel job (JobCancelled → JobInterrupted) |
| `/api/eval/history` | GET | Persisted runs (SQLite store) |
| `/api/eval/history/<id>` | GET | One run detail |
| `/api/eval/export/<id>` | GET | Export report (`format=json|csv|html`) |
| `/api/eval/regression` | POST | Standard regression suite vs saved baseline |
| `/api/eval/regression/latest` | GET | Latest regression verdict badge |
| `/api/eval/regression/baseline` | POST | Mark a run as the baseline |
| `/api/eval/tuner` | POST | AIParams auto-tuner (hard budget) |
| `/api/eval/tuner/best` | GET | Latest tuner best result |
| `/api/eval/tuner/apply` | POST | Write best weights into config.json (returns diff) |

## Important Notes

- `config.json` is **gitignored** (`.gitignore` has `*.json`) — it lives only
  on the local machine. API keys belong in env vars only (`DEEPSEEK_API_KEY`).
  Two endpoints write it (game-page `/api/config` POST and `/api/eval/tuner/apply`);
  both share `_CONFIG_WRITE_LOCK` and write atomically. Because it is not in
  git, a bad write cannot be reverted via git — the tuner-apply endpoint
  validates weight keys against the search space for this reason.
- The frontend uses **no framework** — all DOM manipulation is vanilla JS. Templates are Jinja2.
- `@dataclass(frozen=True, slots=True)` is the standard pattern for value objects.
- AI is timeboxed: 75s default per turn in game loop, configurable per agent.
- `state_utils.py` has shared helpers used by both `Game` and simulation code — be careful when modifying.


<!-- project-hub:integration:start -->
## 项目总览接入约定

- 本项目的开发计划与验收证据继续保存在原有项目文档中，无需为总览维护额外进度摘要。总览直接读取本地 Git 提交；不再要求更新 `PROJECT_STATUS.md`，也不删除其他会话留下的状态原文。
- 若本项目已接入主要网页，入口以根目录 `PROJECT_WEB.json` 和 `WEB_ENTRY.md` 为准。修改网页入口、启动命令、依赖、端口或停止方式时，同步更新配置、统一启动脚本及入口说明，并验证启动、打开和停止。
- 使用 `start_web.bat`、`stop_web.bat`，需要加载后端或构建改动时使用 `start_web.bat restart`。开关由 Project Hub 统一管理；不要另起重复服务、按端口直接杀进程或自动换端口。
- Git 提交标题准确描述实际改动，不把提交活动视为完成度或验收证明。更新入口不构成提交授权；每次 commit 仍须向用户确认来源分类和具体模型，遵循既有 Origin 规则。
- 多会话修改前重新读取相关文件，只修改自己负责的内容；保留个人关注和备注。已有会话需重新读取本段，本约定不会自动同步会话或发送任务。
<!-- project-hub:integration:end -->
