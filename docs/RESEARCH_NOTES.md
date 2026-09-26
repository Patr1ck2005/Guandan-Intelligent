# 算法研究笔记与路线图

> 本文记录**影响方向**的外部证据、本项目自己的实测结论，以及据此排定的
> 实现顺序。每条都标注证据等级：**公开证据**（附链接）/ **本项目实测** /
> **推理假设**（未验证，须实验证伪）。
>
> 维护规则：新证据先改变这里的判断，再改代码；被证伪的条目保留并标注。

## 0. 目标与约束

目标：**最聪明、最有陪练与教学意义**的掼蛋算法。约束：CPU-only、纯 Python、
单决策 ~10s、无深度 RL 训练预算。设计哲学：全局适用（不做阶段分叉）、
逐步收敛（算力↑ ⇒ 估计↑）、超参数少（智能旋钮 6 个）、严谨可测。

## 1. 三条改变方向的硬证据

### 1.1 CRN（决策级候选共享样本）不是无条件降方差 —— **公开证据**

Yadav et al., *Using Common Random Numbers for Simulation-based Planning
with Rollouts*, arXiv [2605.04732](https://arxiv.org/abs/2605.04732)，
**Proposition 1** 构造出 `var(X_D) > var(X_I)` 的 MDP：CRN 的方差**可能高于**
独立采样。可证降方差的条件是"被比较的策略在某深度之后完全一致"。

含义：`mc_decider` 的 CRN 默认值是**经验假设**，不是定理。必须消融验证。
同时必须区分两个层次的"配对"：
- **match 级配对种子**（同牌局跑两配置）——标准做法，有 DouZero 先例
  （[每副牌打两次、交换阵营](https://ar5iv.labs.arxiv.org/html/2106.06135)），安全；
- **decision 级候选共享样本**（本文所指 CRN）——无保证，须实测。

**本项目实测（`tools/probe_crn_variance.py`）**：等算力下比较配对差方差
（决定"选谁"的量）与边际方差。三种规模的结果：

| 规模 | 配对差方差比 CRN/IND | 边际方差比 | 逐位置范围 | top-2 选对率 |
|---|---|---|---|---|
| 2 位置 / S=8 / 4 rep | 0.41 | 1.07 | — | 持平 |
| 6 位置 / S=16 / 12 rep | 0.87 | 0.87 | 0.37 – 1.54 | CRN 5/6 更好 |
| **10 位置 / S=16 / 40 rep（终版）** | **0.78** | **0.98** | **0.00 – 1.31** | **CRN 7/10 更好** |

**结论**：CRN 把**配对差方差**平均降低约 22%（0.78），而**边际方差几乎不变**
（0.98）——这正是"比较型方差缩减"技术的理论签名（只改善候选间的比较精度，
不改善单个候选的估计精度）。逐位置仍可反向（最大 1.31），与 arXiv 2605.04732
命题 1 的预言一致（该反例是"存在"，而非"必然"）。因此：
- CRN **保持默认开启**：它精准改善了决定"选谁"的那个量，且无额外算力成本；
- 但它**不是公理**：任何涉及采样/评估的改动都必须报本项目的方差比；
- 该探针（`tools/probe_crn_variance.py`）是后续采样升级（分层采样、对偶镜像）
  的**对照基线**。

### 1.2 PIMC 的 strategy fusion 有"只加一个整数深度"的修法 —— **公开证据**

Arjonilla/Saffidine/Cazenave, *EPIMC*, arXiv [2408.02380](https://arxiv.org/abs/2408.02380)：
把**完美信息叶评估器推迟到深度 `opt`**；`opt=1` 即标准 PIMC。定理：加大 `opt`
最坏情况下不会让 fusion 变差，且**总存在**某个 `opt` 严格减小它；有限博弈
存在某深度**完全消除**它。

含义：这是"全局适用 + 逐步收敛 + 1 个整数超参"的路线，与项目哲学吻合，
且与我已否定的"多层 IS-MCTS 树扩展"是**不同机制**（叶评估时机 vs 信息集
节点 UCB 分配）。**推理假设**：我们的 `informed` 内层策略是完美信息的，
它在 rollout 中"表现得像知道对手手牌"（information revelation），这可能是
"内层越强、搜索收益越小"的原因——须由第 6 项消融证伪。

### 1.3 Guandan 已有公开 benchmark，且公认无人超人类 —— **公开证据**

*OpenGuanDan*, arXiv [2602.00676](https://arxiv.org/abs/2602.00676)（南邮+南大+网易伏羲，
代码 [GameAI-NJUPT/OpenGuanDan](https://github.com/GameAI-NJUPT/OpenGuanDan)）：
Java 模拟器、7 个内置 agent（GS2 博弈论 / DanZero / SDMC 学习型 + 4 规则型）、
成对竞赛与人机对战评估。**学习型大幅强于规则型，但都未达超人类。**
复杂度口径：信息集规模 ~10³⁶、信息集总数上界 ~10¹¹⁸、动作空间 ~10⁴。
（该文**未**给出掼蛋 NP/PSPACE-hard 的形式化证明——不要引用不存在的结论。）

DanZero 训练成本 30 天 / 160 CPU / 1 GPU；DouZero 4×1080Ti 数天；DeltaDou 2 个月
→ **RL 路线在本项目预算下不可行**，只有其**评测方法论**可迁移。

## 2. 统计功效：为什么 20–50 局看不出单决策改动

**推理推导（可复核）**：n 局、p=0.5 时 `SE(p)=0.5/√n`。
- n=40 → SE≈7.9pp → 95% CI 半宽 ≈ **±15.5pp**；
- Elo 差的标准误 `SE(d)≈347/√n` → n=40 时 ≈55 Elo，CI ≈ **±108 Elo**。

结论：**40 局只能发现 ≥15pp 的巨大效应**，无法判定单决策级算法改动；
round-robin 的 Elo 排名在几十局规模下几乎没有信息量。

补救（按价值排序）：
1. **决策级 regret 基准**：用精确解给决策点打标，逐点比较 → 方差比"一局胜负"
   小 1–2 个数量级；项目已有 exact solver + `scenario_bank.py` + 金标准夹具。
2. **配对差 CI**：报"同种子逐局差值"的 CI（配对收益 `1/(1-ρ)`），而非两条独立
   Wilson 区间；两个口径都要报，否则无法证明配对起了作用。
3. **GSPRT 提前停止**（Stockfish Fishtest 做法）：保持错误率的前提下大幅省样本。
4. Elo/Glicko 仅用于**长序列**趋势；图上必须画误差棒与基线重定断点。

## 3. 按性价比排序的实现清单

| # | 项 | 依据 | 状态 |
|---|---|---|---|
| 1 | **决策级双基准**（残局精确解标签 + 中局共享池价值） | §2 | **已完成**：`tools/bench_decision_regret.py`（200 点）+ `tools/bench_midgame.py`（48 点） |
| 2 | **配对协议硬化**：拆开 match 级配对与 decision 级 CRN；配对差 CI；GSPRT | §1.1 §2 | **部分完成**：CRN 消融探针 `tools/probe_crn_variance.py` 已出结论（§1.1）；GSPRT 待做 |
| 3 | **采样升级**：分层采样 + 对偶镜像（交换两家对手手牌） | 推理 | 待做 |
| 4 | **`ismcts` 从 1 层 UCB 换成 Sequential Halving / SHOT** | 公开证据 | 待做（中局基准显示 ismcts 仅与 blind 持平，有提升空间） |
| 5 | **EPIMC：叶评估推迟 `opt` 层** | §1.2 | 待做（**§5 发现 2 已给出支持证据**） |
| 6 | **内层信息集一致性消融**（前 k 层用 blind 视野） | §1.2 推理假设 | 待做（与 5 不可同时改） |
| 7 | Pass 历史 → 采样**似然重加权**（软约束） | 推理 | 最后做 |
| 8 | **CEM/CMA-ES 替换 tuner 的随机搜索** | 推理 | 待做 |

执行顺序：**1 → 2 → 3 → 4 → 8**，再决定 5/6，7 最后。

## 4. 本项目已实测的结论（资产）

| 结论 | 证据位置 |
|---|---|
| 统一打分器默认参数与重构前**逐值等价** | `tests/fixtures/golden_informed_scores.json` + `tests/test_unified_scorer.py` |
| 多层 IS-MCTS（信息集节点 UCB + 强 rollout）**大败**（0-20） | `guandan/ai/ismcts.py` 模块 docstring |
| 价值网截断叶**输给**启发式叶（12-8 vs 3-17，同种子） | `guandan/ai/research/__init__.py` |
| 旗舰 mc-v2-crn 对 blind 100-0、对 ismcts-v4 19-1 | `data/eval_history.db`（`/api/eval/benchmark/summary` 可查） |
| **微小残局（≤4 张）上 blind 的精确 regret 低于 MC/ISMCTS** | `tools/bench_decision_regret.py`（n=12，待放大） |

最后一条值得展开：MC 用**二值胜率投票**，当多个候选的样本全胜/全负时它对候选
**无区分力**，只能任选其一；精确解能区分。这正是"逐步收敛"的边界情形——
**不是"残局换算法"（阶段分叉），而是同一搜索过程在预算足够时应当收敛到精确解**。
这一点决定了后续算法的形态选择：优先考虑**预算自适应的搜索**，而不是
"按手牌数切换公式"。

## 5. 双基准给出的实测图景（本项目最重要的一组结果）

两套决策级基准互补，**排序相反**，缺一不可：

**A. 残局基准**（200 个 ≤4 张的精确解标签决策点，`bench_decision_regret.py`）

| 配置 | 平均 regret（0-10 值域） | top-1 命中 |
|---|---|---|
| **blind** | **1.065** | **0.745** |
| mc-topn | 1.255 | 0.695 |
| mc-full-enum | 1.330 | 0.675 |
| informed | 1.390 | 0.665 |
| ismcts-depth2 | 1.455 | 0.665 |

**B. 中局基准**（48 个 9-11 张决策点，共享池 192 估计价值，`bench_midgame.py`）

| 配置 | 所选牌型价值 | 估计 regret | 配对 vs blind |
|---|---|---|---|
| mc-128 | **0.592** | **0.005** | **+0.056 [+0.032, +0.084] 显著** |
| mc-24 | 0.580 | 0.017 | **+0.044 [+0.019, +0.073] 显著** |
| ismcts-depth2 | 0.545 | 0.052 | +0.009 [-0.017, +0.033] 不显著 |
| blind | 0.536 | 0.061 | 基线 |
| informed | 0.516 | 0.081 | 最差 |

**发现 1**：残局上"贵"不如"廉"，中局上 MC 显著优于 blind——**旗舰的优势是
中局现象**，与 match 级证据（100-0）自洽。任何算法改动必须在**两套基准上都
不退**，只测一套会得出相反结论。

**发现 2（重要）**：中局里 **`informed` 贪心是最差决策者，低于 blind**。
两者是**同一种算法形态**（单步贪心打分），唯一差别是可见信息：informed 看得见
四家手牌。看得更多反而更差 → 这是 §1.2 推理假设（information revelation /
strategy fusion）的**直接实测证据**。含义：把"完美信息打分器"当作**决策器**是错的
（对手会否证你依赖的私有信息），但把它当作 **rollout 内策略**仍然有效（中局
mc-128 最强）。这为 EPIMC 的"推迟完美信息叶评估"提供了本项目的动机。

## 6. 外部锚点候选（"部署别人的模型"的可行性，一手核实）

| 候选 | 许可证 | 权重 | 可用性结论 |
|---|---|---|---|
| **OpenGuanDan** (`GameAI-NJUPT/OpenGuanDan`) | **无 license**（GitHub API `"license": null`）→ 默认 all rights reserved | **无任何权重** | **不能作为强度锚点**。维护者在 issue #1（2026-06-17）明确答复"仅提供训练平台与环境，**不含内置 agent**"。仓库只有预编译 `guandan.exe`/`guandan-linux` 与 Netty 对局服务器 jar；真正掼蛋逻辑仅 6 个 class。**唯一可复用物**：`guandan-java/engine/table.py` 的 in-process `Table(deck_data=..., first_player=...)`，可注入固定 108 张牌并从 Python 逐步驱动 → **规则一致性 diff** 的最小接口（需 JDK 17+，本机为 Java 11） |
| **DanLM** (`dashidhy/DanLM`) | **Apache-2.0 + 第10条非商业附加条款** | **公开** `ckpts/`（DanLM_v1 `.pt`、DanZero_v3_rep_v1t `.onnx`） | **首选外部锚点**：另有 **16 个修复过 bug 的竞赛 baseline bot**，评测脚本支持 `--model-b bot:<name>` **外部机器人接口**；Botzone 掼蛋榜 #1。待核实：checkpoint 实际可下载性与引擎可移植性（README 提及 macOS ARM64） |
| **Danzero_plus** (`submit-paper/Danzero_plus`) | **无 license** | 公开 `q_network.ckpt`（PyTorch, 5.4 MB） | 权重可取但**权属不明**，仅作研究参考，不进入产品路径 |
| DouZero / PerfectDou / DanZero 原版 | — | 需多 GPU/数月训练 | 算法不可迁移；**评测方法论可迁移**（每副牌打两次换阵营） |

**结论**：真正的"抄/部署"路径指向 **DanLM**（有许可证 + 有权重 + 有外部 bot
接口 + 有 baseline bot 群体），而不是 OpenGuanDan（只有环境）。OpenGuanDan 的
价值在于**规则一致性校验**。

### 6.1 定稿（一手核实，见 `docs/OPEN_GUANDAN_STUDY.md`）

| 发现 | 证据强度 |
|---|---|
| **OpenGuanDan 声称的"7 个内置 agent"在仓库里不存在** | **三重独立**：两个 jar 解包后 `com/guandan` 合计仅 9 个 class（全为规则引擎/协议桥，无 agent/model 类）；`guandan.exe` 全量字节扫描后确认是 **Node.js SEA**（非 Java 二进制）；维护者在 issue #1 书面确认 "no built-in agents are included"。**论文 §5.2 与仓库直接矛盾** |
| 无权重、**无 license**、class 版本 61（需 JDK 17，本机 11）→ 实测 `UnsupportedClassVersionError` | 直接实测 |
| **DanLM** 有 license（Apache-2.0 + §10 非商业）+ 公开权重（.pt/.onnx）+ **16 个已修 bug 的竞赛 bot 源码**；但引擎只有 **macOS ARM64** 的 `.cpython-312-darwin.so`，Windows/py3.11 无法 import | 直接核实 |
| **FableDan**（Apache-2.0 + 非商业）：**全套纯 Python**（规则引擎/配子枚举/NumPy 推理/DMC），CPU 可推理 ~20–40ms/决策，**但不含权重** | 直接核实 |
| Danzero_plus 有权重但**无 license**；DouZero 是斗地主且权重不在仓库 | 直接核实 |

**刻度校准（论文数据，n≈106）**：公开最强 GS2 对人类总胜率 **42.5%**，SDMC 39.6%，
DanZero 34.3%——**无人超过 50%**；DanZero 对中级/高级人类仅 36.4%/21.9%。
Botzone 掼蛋天梯 Elo：miai 1300.44、DanLM 1178.45、FableDan 1143.46。
→ **"超过 DanZero"是很低的门槛，不可作为里程碑**。

**推荐路径**（同时满足纯 Python + 无 GPU + 无 JDK + 明确 license + 本机可跑）：
1. 接入 **DanLM 的 16 个纯 Python 竞赛 bot** 作为外部对手，让 Eval Lab 摆脱
   纯内部评测（~2–3 人日）；风险是它们自带 `state.py` 的语义可能与我们的引擎
   不一致 → 必须把**非法返回率**作为独立指标报出，避免"假分歧"。
2. 用 **FableDan 的纯 Python 规则引擎**做规则差分校验（~1 人日）。
   **方法论警告**：差分只能暴露分歧，裁定必须回到规则文本——第三方实现不是
   ground truth。
3. OpenGuanDan 需额外装 JDK、无许可、且给不了 agent → **不作为主线**。

**战略定位**（子代理推理，我认同）：CPU-only、不训 GPU 的前提下，最合理的定位
不是复现 DanLM 的训练规模，而是**在推理/搜索侧做增强**——恰是现有 MC
（determinized sampling + CRN）与残局精确解的强项。
