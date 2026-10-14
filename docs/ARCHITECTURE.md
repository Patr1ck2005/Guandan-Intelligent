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
- 统一后盲评内层使用 `estimate_rounds`，比旧的纯算术启发式慢
  （已按决策缓存 before 手估计）；如需提速见"性能"待办；
- 超时后 agent 线程仍会运行到自然结束（`cancel_futures` 不杀线程），
  因此常驻 executor 在超时时被弃用重建，避免卡死后续决策。
