# Guandan Intelligent

**A Guandan game engine and decision laboratory.** Play against AI, inspect legal choices and compare heuristic, Monte Carlo, ISMCTS and optional language-model agents.

[简体中文](README.zh-CN.md) · [Agent source](guandan/ai/) · [Documentation history](docs/README-history.md)

![Guandan opening table](docs/showcase/gameplay-public-baseline.png)

*Actual browser capture of public revision `88bdabc`, using generated cards and local blind heuristic agents. The original debug view displays all hands; no model API was called. [Capture and reproduction](docs/showcase/README.md).*

```mermaid
flowchart LR
    State[Game state] --> View[Player-visible information]
    View --> Legal[Legal candidate generation]
    Legal --> Agent[Heuristic / MC / ISMCTS / LLM]
    Agent --> Gate[Rules validation]
    Gate --> Table[Flask game table]
    Agent --> Lab[Arena and evaluation lab]
```

*Architecture diagram of the implemented workflow, not a gameplay screenshot or a benchmark result.*

## Explore

| Area | Purpose |
|---|---|
| Game table | Human vs AI play, hints, configuration and action logs |
| Arena | Compare agents on defined hands and scenarios |
| Evaluation lab | Seeded self-play, benchmark history, Elo, tuning and regression tools |
| Agent system | Separate player information, legal candidates, scoring and decision strategies |

## Run locally

The new lobby, table and online replay are available in an isolated local preview. [Setup and release plan](docs/ARCHITECTURE.md#product-v1)

Use Python **3.11+**, from the repository root:

```bash
python -m pip install -r requirements.txt
start_web.bat
```

Open `http://127.0.0.1:8766`. Project Hub runs the invitation-only application. First startup writes a one-use administrator invitation to `instance/service/private/admin-invite.txt`; redeem it at `/login`. Practice and shared tables use the same rules and persisted state. Ordinary algorithms need no model API. B.AI defaults to `deepseek-v4.1-flash / high / 8192`; explicitly choose site quota or an encrypted personal key. See [web entry](WEB_ENTRY.md) and [service architecture](docs/ARCHITECTURE.md#12-backend-contract-v2--modular-monolith).

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

Browser checks are in `tools/`; their existing Playwright setup is separate from ordinary gameplay. The screenshot uses the existing local dependencies and a heuristic-only isolated run; no new benchmark was run.

Offline table recordings have a [proposed workflow](docs/ARCHITECTURE.md#offline-audio-review): natural multiplayer conversation → speech models/LLMs clean and reconstruct using context and rules → automatic review, with brief optional clarification only when needed. No prescribed calls, photos, seat introductions or line-by-line human checking are required; [quick guide](README.zh-CN.md#线下录音复盘准备). Direct audio evidence, inferred candidates and unknowns remain distinct; unconfirmed hidden hands are never invented as facts, and fair player analysis stays separate from hindsight. Implementation and actual model/data-processing authorization are pending; no real recordings are uploaded or paid services purchased in this documentation task.

## Read the implementation

- `guandan/`: cards, combinations, rules, game state, scoring and tribute flow.
- `guandan/ai/`: player views, candidate generation, scoring and pluggable deciders.
- `guandan/arena/` and `guandan/eval/`: scenarios, self-play, metrics and experiment tools.
- `guandan/service/`: authenticated application services, bounded scheduling, persistence and `/api/v1`.
- `guandan/ui/web/`: transitional templates/browser code and retained research HTTP adapters.
- `frontend/`: React and TypeScript client for `/api/v1`.
- `contracts/`: generated OpenAPI 3.1, algorithm metadata and synthetic frontend fixtures.
- [Agent source](guandan/ai/): inspect player-view and decision interfaces before adding an algorithm.

## Status and boundaries

An experimental decision system under development. Rule variants and approximations must be checked against the chosen competition rules; the older README's blanket “complete official rules” description is not a certification. Local fixes can be ahead of the public snapshot. Monte Carlo estimates and Elo depend on their seed set, opponents and evaluation budget, and are not claims of human-level or competitive superiority.

Production uses one Gunicorn worker, HTTP threads and one bounded CPU process. Accepted actions, idempotency receipts and task outcomes are persisted; scheduling and short-lived teaching sessions remain process-local. Restarts recover committed games and interrupt unfinished calls. The LLM integration can incur provider charges and may fall back to a heuristic agent when unavailable; inspect the selected configuration and logs. Public B.AI network acceptance remains deferred.

Frontend rebuilding is a separate phase after backend acceptance. New clients consume the [versioned API](contracts/openapi.json) and [synthetic examples](contracts/examples.json); the current pages remain available during the transition. [Development isolation and handoff](docs/ARCHITECTURE.md#124-opus-接入材料与开发隔离) describes accounts, launch boundaries and required workflows.

## Source and license

Original project history and detailed earlier usage are linked in [documentation history](docs/README-history.md). No repository-wide open-source license is declared in the public baseline. The separately vendored `third_party/danlm_bots` retains its own notices and license; it does not license this whole repository.


Local managed entry: `start_web.bat` / `stop_web.bat`, http://127.0.0.1:8766/ ([details](WEB_ENTRY.md)). The generic Python command above is for a standalone installation. Current architecture and development evidence: [ARCHITECTURE](docs/ARCHITECTURE.md), [RESEARCH_NOTES](docs/RESEARCH_NOTES.md).

The configurable Chat Completions layer supports B.AI, DeepSeek and custom services. New UI profiles default to B.AI `deepseek-v4.1-flash` with `high` reasoning; legacy DeepSeek profiles remain readable. Game and Arena coaching freezes one player's visible position for explanations and follow-up questions without applying moves. Actual model, known usage, latency, cache hits and legal fallbacks are reported; [runtime acceptance and limitations](docs/RESEARCH_NOTES.md#llm-framework-acceptance--2026-10-24) are recorded separately from playing-strength claims.
