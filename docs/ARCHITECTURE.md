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
