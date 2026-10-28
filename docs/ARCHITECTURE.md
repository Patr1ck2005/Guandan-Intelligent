# 架构：掼蛋智能引擎（干净基线）

> 本文档是重构后（clean baseline）的权威架构说明。历史决策与实测结论
> 记录在各模块的 docstring 与 git 提交信息中；本文只描述**当前**结构与
> **必须遵守**的契约。

## 1. 设计哲学

重构确立了四条硬性偏好，新算法必须按其评估：

| 原则 | 含义 | 反例（已被淘汰） |
|---|---|---|
| **全局适用** | 同一套逻辑覆盖开局→中局→残局，不做阶段分叉 | 残局专用求解器进入默认管线、按手牌数切换公式 |
| **逐步收敛** | 算力增加 ⇒ 估计更准（蒙特卡洛、搜索、精确解） | 固定阈值/魔法数做决策 |
| **超参数少** | 智能旋钮 = **6 个**统一权重；其余为算力预算 | 27+ 个散落权重、四套 scorer 各带一套 |
| **严谨** | 契约显式、可测试、可复现；负结果也入库 | 同一概念多处实现且符号/尺度不一致 |

## 2. 分层结构

```
guandan/                     引擎（规则正确性基座，不随算法改动）
  game.py        对局编排：_play_round / _play_trick + 超时护栏
  rules.py       出牌合法性（国标规则；每轮按级牌重建）
  combo*.py      牌型识别与比较    state_utils.py  状态原子操作
  score.py       名次结算          tribute.py      进贡/还贡

guandan/ai/
  sim_core.py        ★ 唯一 rollout：determinize / apply_action / playout
  unified_scorer.py  ★ 唯一打分公式 + Weights(6+1) + 固定子结构
                     （第 7 个旋钮 partner_exit 是**协作机制**开关，默认 0=关闭；
                       实测不跨对手通用，见 RESEARCH_NOTES §15）
  params.py          AIParams = Weights 字段 + 机制/日志开关
  mc_decider.py      旗舰：CRN 配对比胜率（委托 sim_core）
  ismcts.py          变体：1 层 UCB（委托 sim_core；负结果见 module doc）
  agent.py           HeuristicAgent/BlindAgent（共享 blind 决策）、
                     InformedAgent（InformedScorer 适配）、MonteCarloAgent（suggest）
  models/            内层模型适配器：fast（mc 默认）/ informed / blind / round / exact
  research/          归档研究（nn_value 价值网，负结果）
  registry.py        schema + 工厂（新增模型只改这里 + 前端元数据）

guandan/eval/        测量基干：selfplay / metrics / store / regression / tuner
guandan/ui/web/      Flask + vanilla JS（arena.js 竞技场、eval.js 评测室）
tools/               当前可复用工具（stage6/7 验收、capture_golden）
tools/research/      历史阶段脚本（stage0-5，含价值网数据管线）
```

## 3. 两条核心契约（违反即 bug）

### 3.1 状态契约：`current_player`

**任何时刻** `GameState.current_player` 指向**待决策者**：

- 真实对局：`game.py` 在每个决策点写回实际行动者（`_play_trick` 内）；
- 模拟：`sim_core.playout` 在调用策略前写回；
- 出牌/过牌后：`apply_play` / `record_pass` 推进到下一个座位。

```python
# 契约测试
tests/test_sim_core.py::test_playout_decision_point_contract
tests/test_sim_core.py::test_real_game_maintains_current_player_contract
```

### 3.2 模拟契约：`sim_core.playout` 的检查顺序

```
每一步：deadline → terminal → leaf → trick_end → policy(→ 第二次 deadline 检查)
```

- **顺序不可改**：它精确复刻了重构前三个手写 rollout 循环的语义（尤其
  leaf 在 trick 重置**之前**求值）；
- `terminal` = 已完牌 ≥ 3（`did_team_win` 防御性截断到 3）；
- `trick_end` = `pass_count >= 活跃非最后出牌者数量`；
- 奖励 ∈ [0,1]：终局/部分状态为 0/1，`leaf_fn` 可返回连续值；
- **随机性只来自调用方传入的采样**，`sim_core` 不碰全局 RNG。

## 4. 打分器：一个公式，两种视野

```
score = W.tempo  × 轮次节省
      + W.bomb   × 炸弹结构（首发 -5 / 浪费 -4 / 炸对炸 +2）
      + W.team   × 团队结构（无人能压 +8 / 队友可接 +2 / 对手压制 -3；
                             盲评另有 送牌/压牌/护头游/tracker 掩护）
      + W.control× 控制结构（仅盲评：Joker/级牌/K+ 首发惩罚、领出/跟牌）
```

- **子结构是固定派生常量**（`unified_scorer.py` 顶部），不可调、需有理由才改；
- **6 个旋钮**（`Weights`）只缩放子结构强度：
  `tempo_weight / bomb_discipline / team_support / control_preservation /
  pass_threshold / sim_pass_prob`；
- **视野差异**是信息差异，不是公式差异：
  `informed` 精确计数（`len//2`）+ 真实四手压制扫描；
  `blind` 用 `estimate_rounds` 估计 + 公共信息/追踪器信号；
- **旗舰语义有金标准锁**：`tests/fixtures/golden_informed_scores.json`
  （12 个 lead/follow 场景的全部候选分），默认参数下必须逐值相等；
- tuner 的 `SEARCH_SPACE` = 其中 5 个浮点旋钮，因此调参能触达**所有**模型。

## 5. 决策器家族

| id | 定位 | 说明 |
|---|---|---|
| `mc` | **旗舰** | 确定性采样 + CRN 配对比较（同一样本池评估所有候选）；预算旋钮全留 UI |
| `ismcts` | 变体 | 1 层 UCB；`rollout_depth` 截断用**启发式叶**（价值网叶已移除） |
| `blind` | 基线 | 统一公式 blind 视野；**行为已重定基线**（历史对比数据不跨基线混用） |
| `llm` | 功能 | DeepSeek 端到端；仅适配统一打分引用，不参与算法对比 |
| 内层 `fast/blind/informed/round/exact` | 模拟内策略 | `fast` = **mc 默认**（面板 PASS，RESEARCH_NOTES 27.8）：最小可压/炸弹/过牌 + 最大非炸弹结构先出，比 informed 快 ~5x；`exact` = 残局精确解（可选、非默认） |

## 6. 研究归档（负结果也是资产）

`guandan/ai/research/nn_value.py` + `tools/research/stage4_5_*`：numpy 价值网。
实测：83.6% 留出精度、分桶校准健康，但在 depth=2 截断叶上**输给启发式**
（对 blind 12-8 vs 3-17，同种子）；二值化阈值还会整体压塌 UCB 信号
（wr=0.000 / wr=1.000 两面）。复线需：候选感知特征、以 rollout 策略分布
采样的训练数据、更深截断。

## 7. 测量方法论（改动必须过这套验收）

> 统计功效的现实：40 局、p=0.5 时 95% CI 半宽约 **±15.5pp**（`SE=0.5/√n`），
> Elo 差 SE≈`347/√n`。**几十局只能发现 ≥15pp 的效应**，判定单决策级改动
> 必须用决策级指标。详见 `docs/RESEARCH_NOTES.md` §2。

1. **配对种子**：改动前后用**同一 base_seed** 跑同规模对局，逐局可比；
   报"配对差 CI"与"独立胜率 CI"**两个口径**（配对收益 `1/(1-ρ)`）；
2. **决策级 regret 基准**（首选证据）：固定一份带**精确解标签**的决策点清单，
   逐点算 `regret = V* − V(选择)` 与 top-1 命中率，配对 bootstrap CI
   （`tools/bench_decision_regret.py`；标签来自 `EndgameExactSolver` 的值向量）；
3. **Wilson 区间**：比例类指标必须附 95% CI（`guandan/eval/metrics.py`）；
4. **CRN 是假设不是公理**：同一决策内候选共享样本池（`mc_decider` 默认开）
   有反例（arXiv 2605.04732 命题1）。改动涉及采样/评估时必须用
   `tools/probe_crn_variance.py` 报**本项目的方差比**，不能只在文档里断言；
5. **崩溃韧性**：长跑用分块（`stage6_confirm_mc.py` 的 `seed_offset`），
   每块独立入库，机器中断最多损失当前块；
6. **入库**：全部结果 `store.store_run` 到 `data/eval_history.db`
   （图表见 `/api/eval/benchmark/summary` 与评测室「基准图表」）；
7. **不退化门槛**：match 级只作粗门槛（旗舰对基线 ≥90%），**不作为**
   单决策改动的判据；判据以第 2 项为准。

## 8. 新增算法检查清单

1. 判定它是否满足第 1 节的四条原则；不满足就写进 `research/` 而非默认路径；
2. 智能参数**只能**加到 `Weights`（超过 6 个需要强理由）；
3. 模拟一律委托 `sim_core`，不得自己写 rollout 循环
   （验收：`grep -rn "for step in range(200)\|for _ in range(200)" guandan/` 只应命中 `sim_core.py`）；
4. 在 `registry.py` 注册 + 同步 `arena.js` / `eval.js` 元数据；
5. 加契约/单元测试；若改动既有语义，先捕获金标准再迁移；
6. 用第 7 节方法做配对验收并入库，然后才提交；
7. 提交信息记录：改了什么、为什么、实测数字、失败风险。

## 9. 已知边界

- `blind` 基线行为已重定义：跨重构的历史胜率不可直接比较（CI 与配对种子可比）；
- 统一后盲评内层使用 `estimate_rounds`，比旧的纯算术启发式慢（已按决策缓存 before 手估计）；
- 通用 agent 超时后线程仍会运行到自然结束；LLM HTTP 自身另有 60 秒总预算。常驻 executor 超时时弃用重建，避免卡死后续决策。

## 10. LLM 公共层与固定局面教学（2026-10-24）

本节记录本地版接口；2026-10-28 的邀请制入口及资源归属以 §11 为准，旧入口仅供兼容测试。

`ai/llm/config.py → transport.py → agent.py / coach.py` 共用现有 httpx 的 Chat Completions 协议。`client.DeepSeekAPIClient` 保留为兼容导入。游戏沿用 `choose_play(PlayerView)`，竞技场与评测沿用 `AnalyzeResult`。新界面通过 `/api/llm/profiles` 和 registry 读取同一份服务、模型和参数 schema，不维护三份 LLM 参数表。

- 新配置默认 B.AI：`https://api.b.ai/v1`、`deepseek-v4.1-flash`、`high`、8192 输出 token。DeepSeek 官方和自定义基础地址也可配置。缺少 provider 的旧配置仍解释为 DeepSeek；自定义地址原样作为 API 前缀，客户端追加 `/chat/completions`。
- 密钥只在服务端从 `api_key_env` 指定的进程环境解析，兼容既有 dotenv 加载；没有新增 Windows 注册表读取。API、存储和缓存均不序列化密钥，配置只公开环境变量名。
- HTTP 总预算最多 60 秒，包含重试和等待。最多重试一次，仅网络暂时故障、429、5xx；401/403、其他请求错误和截断不重试。空 SSE 心跳、空 choices、usage-only 事件均可处理；缺少最终文本/结束原因或 `length` 截断作为失败。推理片段不充当最终答案。
- 候选与自由模式的最终动作（包括过牌）都过 RulesEngine；失败采用配置的回退策略（默认启发式），回退动作再校验。缓存键包括服务地址、模型、完整消息和参数，只有业务校验成功才写缓存；命中不会再次计费或记为真实 LLM 成功。
- 结果包含实际模型、决策/快照 ID、来源（llm/cache/fallback/forced）、延迟、finish reason、usage 和错误类别。用量缺失时保持未知；汇总为已知 token 数，价格无可靠来源时费用为 null。评测保存逐调用与对局归属，公开配置参与模型身份；历史图表按规则版本隔离，旧/未知规则不连入当前规则 Elo 曲线。
- 游戏解释保存在当前浏览器游戏对象中，并关联轮次、墩、快照、决策与实际动作；新轮清空。界面将最终回答中的简短解释标为“模型生成解释”，不拼接按玩家编号查询的全局日志。

教学接口：`POST /api/coach/sessions` 接收 `source=game|arena`、竞技场 `sim_id`、`perspective` 和公共 `config`，返回会话 ID、快照 ID、引擎事实与经过校验的启发式候选。游戏只允许本人 P0；竞技场可选玩家视角。`POST /api/coach/sessions/<id>/messages` 接收 `question`，返回回答、候选引用、实际模型、延迟与用量。教练不执行动作、不读取对手手牌；事实、算法估计和生成解释分别展示，未知胜率保持未知。

快照在游戏/模拟器锁内复制，算法分析和 HTTP 在锁外执行。追问只使用创建时的快照及本会话历史；局面变化返回 stale 提示。会话绑定浏览器 cookie，30 分钟过期，最多 128 个并存、每会话最多 20 轮；服务重启后消失，不写长期聊天记录。部署仍为单进程。

运行与验收见 [WEB_ENTRY](../WEB_ENTRY.md) 和 [RESEARCH_NOTES](RESEARCH_NOTES.md#llm-framework-acceptance--2026-10-24)。

## 11. Public service v1

`guandan.service.web:create_app()` 是当前应用入口，保留 Flask、SQLite、vanilla JS 和轮询。`match.py` 复用引擎/规则/结算/进贡，支持任意人类座位；`rooms.py` 管理归属、座位、连接状态和版本；`jobs.py` 统一计算资源。旧 `ui.web.app` 不向公网注册，尤其不提供全手牌调试接口。

- Flask-Login 会话以账号版本撤销；Flask-WTF 校验所有写请求。邀请一次兑换，管理员/普通用户分权，在线上限 20，活动桌上限 5。Eval Lab、调参和服务白名单仅管理员；个人配置、模拟器、任务和教练按账号隔离。
- 应用库 schema 1 保存用户、邀请、配置、凭证密文、牌桌 JSON、动作幂等账本、任务和调用。牌桌变更与命令结果同事务持久化，完成后才替换内存。状态 GET 只读；调度器锁内复制 PlayerView，锁外计算，再验证 `room_id/state_revision/task_id`。客户端动作携带预期版本和唯一 command_id；相同命令返回原回执，旧响应被浏览器拒绝。
- 一个 spawn 工作进程计算算法，两条 LLM 工作线程，每用户最多一条 LLM 任务，最多 4 个在途任务、总队列 32。计算进程每完成 128 个任务后重建，释放跨桌积累的算法缓存，不改变评分逻辑；CPU 任务超时先终止进程再重建。取消不提交动作。重启把在途任务/调用记为 interrupted，活动桌暂停，不重复付费。
- 服务目录独立于原研究库和 config.json。个人 Key 以 Fernet 加密，密文包含用户与服务归属；主密钥与会话密钥在私有文件，不进入发布包/普通配置/数据库。`tools/service_backup.py` 分别备份数据库与密钥，并在独立目录恢复验证；轮换先保留新旧密钥行，执行 `python -m guandan.service.manage rotate-database`，验证恢复后再退役旧密钥。
- 服务引用由管理员定义 HTTPS 地址、模型白名单和站点环境变量映射；普通用户只提交 profile/model/funding/speed。调用在首次发送前原子记账，Asia/Singapore 日配额 20/用户、200/站点。失败/超时计入，重试共用逻辑额度，缓存和强制过牌不计；缓存按用户、来源、凭证版本及完整请求隔离，最多 512 条。费用未知。
- `POST /api/rooms`、`/api/rooms/join`、`/api/rooms/<id>/commands`、`/presence` 管理牌桌。空位补 AI，真人 120 秒超时或离线 30 秒后托管；全部离线暂停，回来恢复。玩家收到本人手牌、公开行动/进贡及其他人数，不收到其他手牌或私有模型解释。
- `POST /api/rooms/<id>/analyze`、竞技场分析、教练创建/消息返回 task_id；`GET /api/tasks/<id>` 和所属任务 cancel 统一处理。教练 source 为 room/arena，快照绑定用户自己的 PlayerView，内存保留 30 分钟、每用户最多 4 个、每会话 20 轮。局面版本变化即标 stale，教学不会落子。
- 生产仅 Gunicorn 单 worker、多线程 HTTP，loopback 8766 后接独立 Cloudflare Tunnel；不支持多 worker 的分裂内存状态。systemd 限制应用 384 MiB/100% CPU、Tunnel 96 MiB/25% CPU。依赖锁位于 `deploy/requirements.lock`。本机仍由 Project Hub 管理。

部署程序为 `deploy/install.sh` 与 `tools/cloudflare_guandan.ps1`。后者只拥有 guandan 子域和专用 tunnel，遇占用拒绝覆盖；prepare 不发布 DNS，publish 才建立已核对的记录。发布前使用 Git archive 确定提交，不含 `.env`、instance、数据库或个人 Key。当前实测与尚未通过门槛只在 RESEARCH_NOTES 维护。

运维恢复顺序：

1. 在线备份运行 `tools/service_backup.py --data /var/lib/guandan --backup /var/backups/guandan/<batch> --keys /root/guandan-key-backups/<batch>`。两个目录必须不同且不嵌套；SQLite backup API 产生一致副本，并在独立验证目录检查数据库及每条凭证的解密。保留私有环境 `/etc/guandan/service.env` 和 Tunnel token 的独立受限备份；它们不属于数据库备份。
2. 恢复到生产前，仅停止 `guandan.service`；将当前应用/历史数据库及同名 WAL、SHM 移入本次恢复的可回退目录，再复制同批数据库与匹配的 `master.key/session.key`。数据库不能与另一批主密钥拼接。数据目录属主恢复为 guandan，密钥权限 0600；重启后验证登录、凭证解密和暂停牌桌，不自动重发旧调用。不要在活跃 WAL 库上直接覆盖主数据库文件。
3. 轮换先完成上述备份并停止应用。在私有主密钥文件首行放入新 Fernet key，保留旧 key 行，以同目录临时文件原子替换；使用 `python -m guandan.service.manage rotate-database --data /var/lib/guandan` 重加密全部凭证。重启后重新备份和独立恢复验证，再按保留策略退役旧 key；旧数据库备份仍须保留对应旧 key。不要把生成的 key 打到终端、日志或提交消息。
4. 仅回退代码时，核对目标发布包的 schema 与当前库兼容，再切换 `/opt/guandan/current` 并只重启本应用；不同时回退数据库而丢掉新用户/动作。若未来迁移不向后兼容，先停止服务并按配套数据库备份恢复，不能机械切链接。当前 schema 1 的回退/前进已实际验收，见研究记录。


## 12. Backend contract v2 — modular monolith

2026-10-28：从 `381ce6b` 在 `codex/backend-contract-v2` 收敛后端。当前实现与验收状态见研究记录的同名小节；§11 的 schema 1、两个逻辑 LLM 工作线程描述属于上一发布版本。

依赖方向为前端 → HTTP → 业务服务 → 领域内核。Flask、SQLite、httpx、登录和加密组件保留，Pydantic 2.13.5 仅用于 API/配置边界。生产仍为单 Gunicorn worker、8 HTTP 线程、一个 CPU 进程、最多两个实际模型 HTTP 调用，同域 Cookie/CSRF 与轮询；不增加 Node 常驻服务、WebSocket 或新域名。

### 12.1 领域与执行边界

- `transitions.py` 统一合法动作提交、轮转、墩结束、进贡准备和结算；`match.py` 管理可持久化牌局。Game、多人 Rooms、私人 Simulator 共用转换。`service/match.py` 仅兼容导入。
- `PlayerView` 不再保存原始 GameState 或对手手牌。它复制公开桌面与行动列表，行动记录不可变；`simulation_state()` 只产生本手牌及公开信息，MC/ISMCTS 先采样再构造对手状态。`ResearchView` 明确表示私人模拟器、离线研究或采样后的全信息能力；真人牌桌不能构造该能力，教练即使来自私人模拟器也使用公开投影。评分权重及 `sim_core` 终止检查顺序不变。
- `Rooms`、`Arena`、`AnalysisService`、`Coaching`、`Evaluation` 接收显式依赖，可以脱离请求上下文调用。`arena/simulator.py`、`eval/benchmark.py` 不再依赖旧网页模块；服务不动态替换旧路由函数。旧 `/api` 与 `/api/v1` 调用同一套服务。
- Jobs 的逻辑编排与实际 CPU/网络执行分开。CPU 按牌桌、交互、批处理优先级，同级按用户轮询；评测、回归、调参和题库生成在决策/求解边界交还工作进程。不可分片的纯计算提供 idle-only 排队和中断重排机制。模型 HTTP 用两席有序准入，每用户仍最多一个模型任务；排队不扣额度，发送前原子记账，内部重试共用一次额度。
- 取消和提交在应用数据库写事务中竞争。提交先取得领域锁，再打开事务，动作/任务结果同事务保存，提交后才发布内存状态。取消先成功则不落子、不提交回答；提交先成功则取消返回 complete。账号停用取消在途任务，房主停用暂停牌桌。已经发出的调用保留账本，不伪称撤销费用。
- 牌桌锁索引使用独立互斥量，不能在持有 SQLite 写事务时等待房间目录锁。完成/失败结果一旦可见即可准入下一任务；日志收尾不能继续占用用户名额。已取消但实际网络尚未结束的任务仍占用名额。
- 教练基于会话副本推理，回答校验并提交成功后才替换历史。消息必须携带 `message_id/session_revision`；相同消息返回同一任务，冲突或旧版本返回 409。会话 30 分钟过期，每用户最多 4 个，活跃任务不被清理；重启不恢复聊天。

### 12.2 正式 API 与前端接入

权威契约为 [OpenAPI](../contracts/openapi.json)，样例为 [examples](../contracts/examples.json)，算法参数目录为 [algorithms](../contracts/algorithms.json)，实际入口清单为 [routes](../contracts/routes.json)。由 `python tools/export_api_contract.py` 从运行路由和 Pydantic 模型生成；样例是 seed 47 的合成数据，不是生产数据或运行验收。

样例覆盖大厅、27 张起手、AI 等待、暂停、结算、进贡、整场结束、私人模拟器、算法分析、教练和六种任务状态。结算/进贡/结束样例由真实领域转换生成（固定种子完整走过 11 局）；示意耗时是固定展示值，不作性能证据。JSON 共 22 份样例，每份按对应模型校验；OpenAPI 每种结构只嵌入一个示例，避免重复膨胀。

`GET /api/v1/session` 返回身份及 CSRF token。登录/邀请/写请求统一带 `X-CSRFToken`；登录成功后使用新 token。普通用户不能访问 `/api/v1/admin` 和 `/api/v1/eval`。`GET /api/v1/catalog` 提供服务模型白名单、算法范围/默认值及能力；普通用户不能提交服务 URL、Key 环境变量或自定义地址。

异步创建返回 202 和 task_id，轮询 `GET /api/v1/tasks/{tid}`。状态为 queued/running/complete/failed/cancelled/interrupted；`result.type` 区分 room_action、analysis、arena_analysis、coach_snapshot、coach_answer、evaluation。legacy 仅解释旧版本已保存的任务。`network_ms/compute_ms/queued_ms/commit_ms` 分列；模型费用未知仍为 null。`POST .../cancel` 返回最终状态，不能只凭 HTTP 200 把完成任务画成已取消。

房间动作携带 `room_id/state_revision/command_id`，重复提交返回原回执。客户端收到房间或版本不匹配的响应应丢弃；409 后刷新状态并让用户核对，不能自动重放未知结果的出牌。重试轮询和心跳可退避，不能自动重试付费消息的新 ID。错误结构固定为 `error.code/message/request_id/fields`，UI 依据 code 而不是中文文本分支。

前端重建仍由 Opus 负责：独立源码/构建产物，生产同域静态托管，桌面与手机等同验收。不得读取旧页面才能接入，不覆盖全局 fetch，不依赖 Jinja 注入或 HTML 改写，不复制规则、权限或收费计算。旧页面的 service-bridge 及 HTML 兼容改写仅供过渡，后端验收后才正式交接；新前端通过功能与用户视觉验收后再退役这些专用适配。

### 12.3 配置、数据与诊断

新牌桌冻结 execution_config；新分析读取保存的默认配置，运行中牌桌不跟随变动。调参保存的 blind 权重影响随后创建的 blind 配置及显式选择 blind 的内层，不能宣称它改变 fast 策略。任务记录规则/快照版本、实际参数及配置哈希；调用账本另外记录实际模型配置，不含 Key、完整提示词或凭证指纹。

应用 schema 3 与牌局 snapshot_version 1、规则版本独立。迁移按顺序执行：完整性检查、逐条验证旧牌局、事务升级；未知未来版本或坏数据停止启动，不重建库。`RuntimeResources` 注入独立 history.sqlite、scenarios.json、cache.json，CLI 保留旧默认路径。测试可绑定多个资源集合而不切换全局环境变量。

请求与任务诊断按 request/user/room/revision/task/call 关联，只记录允许的标量字段。服务运行时禁用原研究日志中的手牌/模型文本输出，研究工具仍可单独记录。任务大结果保留 24 小时，清理不删除状态、幂等回执、调用账本或研究历史。应用关闭依次停止牌桌调度、工作队列/进程、历史库连接。

升级先使用 `tools/service_backup.py` 将数据库与密钥分别备份，并在独立目录实际恢复、迁移和解密验证。旧 schema 1 发布包不能直接读取 schema 3；代码回滚必须选数据库兼容的后端检查点。回到更早基线须在停止服务后恢复配套数据库备份，不能以直接切链接冒充无损回滚。

### 12.4 Opus 接入材料与开发隔离

后端交接门槛及固定提交见研究记录；材料就绪不等于已委派前端。Opus 只需读取本节、OpenAPI、examples 与 algorithms，无需阅读旧 HTML/JS。

当前后端实现固定于 `dab7f9c5b28d735b39951fee2519e1edf7cbbe4a`，API `1.0.0`、应用 schema `3`、牌局快照 `1`、规则 `sequences-bombs-20261015`。是否可正式开始前端，以研究记录的最终验收结论为准。前端源码使用独立 `frontend/` 目录，框架和视觉由 Opus 选择；后端保持本节契约，新增接口先更新 Pydantic、OpenAPI、样例和对应验证，再供前端使用。旧模板、旧脚本及线上默认入口在切换验收前保留。

在独立开发数据目录运行 `.venv/Scripts/python.exe tools/prepare_frontend_dev.py --data instance/frontend-dev-handoff`。目标已存在时拒绝覆盖；生成一个管理员、三个普通账号、独立加密/会话密钥、空历史库和空默认配置，不导入生产数据、研究历史、个人 Key 或管理员邀请。账号密码仅在该目录 `private/development-accounts.json`，不可提交或放入前端包。本轮已生成该目录用于后续开发。开发服务的站点付费配置引用 `GUANDAN_FRONTEND_DEV_BAI_KEY` / `GUANDAN_FRONTEND_DEV_DEEPSEEK_KEY`，默认均不配置，不继承操作者的站点付费来源。

开发副本沿 Project Hub 启动、打开、停止，端口仍为 8766；该副本的 `PROJECT_WEB.json` 将 `GUANDAN_SERVICE_DIR` 及历史/题库/缓存/日志路径指向独立开发目录，`prepare` 设为空列表（开发目录已经初始化，不运行原有数据导入步骤）。切换前先停止原受管服务，同机不能同时占用 8766。当前主工作区仍使用原本机入口，未切换到开发库。开发依赖用 `pip install -r requirements-dev.txt`；生产只安装 deploy/requirements.lock。

模拟模式直接消费合成 fixtures；真实模式先 `/api/v1/session`，再登录/兑换及目录查询。验收顺序为账号与过期会话、大厅/准备/开局、四视角动作和冲突、异步分析/取消、冻结教学/版本冲突、私人竞技场三个模式、设置/凭证/用量、管理员评测/配置。手机与桌面都实际操作；模拟回答明确标注，不能当作真实 LLM 验收。前端不得依据推测的对手牌或客户端计费结果驱动业务。

接入时需显式处理以下约定：

| 契约 | 前端行为 |
|---|---|
| `unauthenticated` / `csrf_invalid` | 保留非敏感草稿，重新初始化会话；不能重发未知结果的动作或付费消息 |
| `state_conflict` | 刷新所属房间或教学会话版本，由用户决定下一动作 |
| `rate_limited` / `capacity_unavailable` | 显示等待及可重试状态，避免重复创建任务 |
| `complete` 与 `result_expired=true` | 显示结果已过期；不把缺失结果判为仍在运行 |
| `cancelled` / `interrupted` | 停止轮询并解释终态；已发送模型请求可能已计额 |
| `coach_answer` | 始终展示原 snapshot_id，对照当前房间版本提示旧局面；不自动落子 |
| `usage=null` / 费用未知 | 保持“未知”，不能换算为零 |

卡牌 ID、花色和本手牌排序属于显示处理；合法动作、候选、结算、权限和额度以服务端返回为准。展示需区分引擎事实、算法估计、模型生成解释。开发代理只领取隔离账号文件，不读取 `instance/service`、公网环境文件、生产数据库或任何个人 Key；交接包不包含这些内容。
