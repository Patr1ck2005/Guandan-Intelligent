# OpenGuanDan 及同类公开掼蛋智能体：复用 / 部署可行性研究

> 研究日期：本机实测
> 研究方式：GitHub REST API + raw.githubusercontent.com + 仓库 issue + arXiv 全文 HTML（含 ar5iv 镜像）+ Botzone 天梯 + **jar/二进制实际下载解包** + **本机 JVM 实际运行测试**
> 取证边界：**所有下载均在 `%TEMP%\ogd_study\` 下进行，未改动本仓库任何文件**（本次仅新增本文件）。
> 证据分级：**【一手】** = 我实际取到了页面/文件并读到原文；**【二手】** = 只见到引用或他人描述，未取到原文。**本报告中所有关键结论均为【一手】。**

---

## 一、结论先行

1. **OpenGuanDan 仓库真实存在，但"7 个内置智能体"在仓库里不存在。**
   论文第 5.2 节白纸黑字写 *"This repository includes both learning-based and rule-based agents"*，并逐个介绍 GS2 / DanZero / SDMC 与 Rule One–Four 共 7 个 agent。但我**实际解包了它发布的两个 jar**：`com/guandan` 下合计只有 **9 个 class 文件**，全部是规则引擎与协议桥，**没有任何 agent 类、没有任何模型类**；**另外 40.7 MB 的 `guandan.exe` 经全量字节扫描，确认是 Node.js 打包的 WebSocket 服务器（不是 Java 二进制），同样 0 命中 agent/权重标记**。维护者 z-zch（COLLABORATOR）在 issue #1 中书面确认：*"At present, this repository solely provides the training platform and environment for Guandan; **no built-in agents are included**."*
   → **场景 a（跑他们的内部锦标赛取强度锚点）与场景 c（把他们的 agent 部署为对手）在 OpenGuanDan 上不可行，可做工作量为 0，因为根本没有 agent 可跑。**

2. **OpenGuanDan 不含任何预训练权重，且没有任何 license。**
   两个 jar 内"权重类文件"（`.pt/.pth/.ckpt/.onnx/.pb/.h5/.pkl/.npz/.params/.bin`）计数 **= 0**，`guandan.exe` 全量扫描对 `q_network`/`.onnx`/`.ckpt` 也 **0 命中**；仓库 tree 仅 13 个条目、`truncated: false`，无权重文件；`releases` 返回 `[]`；GitHub API 返回 `"license": null`，且仓库内不存在 LICENSE 文件。
   → **无 license = 默认"保留所有权利"**。即使 jar 可用，也不宜把其代码或产物并入本仓库分发。这一条请你们按自己的法务判断定性，我只陈述事实。

3. **OpenGuanDan 唯一真正可复用的东西是"规则裁决能力"，且它需要 JDK 17+，本机跑不起来。**
   我实测：`guandan-java-action.jar` 内 class 文件版本为 **major=61（Java 17）**，而本机只有 **OpenJDK 11.0.32**，直接运行报
   `UnsupportedClassVersionError: ... class file version 61.0, this version of the Java Runtime only recognizes class file versions up to 55.0`。
   它的 `guandan-java/engine/table.py` 提供了 `Table(deck_data=..., first_player=...)` 这一**可注入固定 108 张牌局**的进程内接口，是做"同牌双引擎差分"的理想形状——但需要先装 JDK 17，且规则逻辑是**编译字节码**（出分歧时读不到源码定位）。

4. **真正可用（有权重或有权许可）的替代锚点是 DanLM 与 FableDan，但它们各缺一半。**
   - **DanLM**：Apache-2.0 **+ 第 10 条非商业附加条款**（是明确的 license），公开 `.pt`（47.4 MB / 31.2 MB）与 `.onnx`（2.6 MB / 2.4 MB）权重，并附带 **16 个"已逐个修 bug"的官方竞赛 baseline bot 源码**。**但其引擎与评测器只以 macOS ARM64 + Python 3.12 的 `.cpython-312-darwin.so` 分发，没有对应的 `.py`**——本机是 Windows + Python 3.11，`scripts/evaluate.py` 直接 `from danzero.eval.agents import create_agent` 会 import 失败。
   - **FableDan**：Apache-2.0 + 非商业条款，**全套纯 Python 源码**（规则引擎、配子组合枚举、NumPy 推理、DMC 训练、Botzone 本地裁判），Python 3.10+、CPU 可推理，**但明确不含任何权重**（*"Trained weights, checkpoints, packaged zips, and reference papers are **not** tracked in git"*）。
   - **Danzero_plus**：公开 `q_network.ckpt`（5,368,401 B，PyTorch），但**同样无 license**。

5. **推荐路线：不以 OpenGuanDan 为主线，改用"FableDan 规则引擎做一致性校验 + DanLM 的 16 个纯 Python 竞赛 bot 做外部对手"，DanZero ONNX 作为第二阶段攻坚项。**
   理由是这三者都能在**本机 Windows + CPU + 无 JDK 17** 的约束下起步：FableDan 与 16 个 bot 都是纯 Python 源码、无 GPU 依赖、有明确许可；而 OpenGuanDan 需要额外装 JDK、无许可、且给不了 agent 与权重。

---

## 二、证据表

### 2.1 OpenGuanDan 仓库本体

| # | 结论 | 来源 URL | 取证 | 实际看到的原文片段 |
|---|---|---|---|---|
| E1 | 仓库存在，2026-01-30 创建，最后 push 2026-03-29，11 star，默认分支 main | `https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan` | **【一手】** HTTP 200 | `"full_name":"GameAI-NJUPT/OpenGuanDan"`, `"created_at":"2026-01-30T08:31:17Z"`, `"pushed_at":"2026-03-29T10:51:51Z"`, `"size":35660`, `"stargazers_count":11`, `"forks_count":5`, `"default_branch":"main"`, `"language":"Python"` |
| E2 | **无 license** | 同上 + `/contents/` + tree | **【一手】** | API 字段 `"license":null`；`/contents/` 返回的 6 个顶层条目（README.md, guandan-java-1.0.0.jar, guandan-java/, guandan-linux, guandan.exe）**无 LICENSE**；完整 tree 13 条目**无 LICENSE** |
| E3 | **无 Java 源码**，全部"Java"内容都是预编译二进制 | `https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/languages` | **【一手】** HTTP 200 | `{"Python":53155}` —— 只有 Python，53,155 字节，与 `guandan-java/` 下 6 个 `.py` 文件之和完全吻合（30370+11334+7706+3472+206+67） |
| E4 | 仓库完整内容 = 13 个条目（未截断） | `.../git/trees/main?recursive=1` | **【一手】** HTTP 200，`"truncated":false` | 仅：`README.md`(11550B)、`guandan-java-1.0.0.jar`(81294B)、`guandan-java/`（README.md, engine/{__init__,environment,moves,table,types}.py, guandan-java-action.jar 2268631B, run_smoke.py）、`guandan-linux`(49,385,478B)、`guandan.exe`(40,758,127B) |
| E5 | **0 个 release** | `.../releases` | **【一手】** HTTP 200 | `[]` |
| E6 | **只有一个 commit，无 parent**（仓库快照） | `.../commits?per_page=100` | **【一手】** HTTP 200 | 唯一 commit message：`"OpenGuanDan: repository snapshot"`，`"parents":[]`，日期 2026-03-29 |
| E7 | 只有 main 一个分支 | `.../branches` | **【一手】** HTTP 200 | `[{"name":"main",...}]` |

### 2.2 "没有 agent、没有权重"的一手证明

| # | 结论 | 来源 | 取证 | 原文片段 |
|---|---|---|---|---|
| E8 | 维护者书面确认**没有内置 agent** | `https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/issues/1/comments` | **【一手】** HTTP 200 | z-zch，`"author_association":"COLLABORATOR"`，2026-06-17：*"At present, this repository solely provides the training platform and environment for Guandan; **no built-in agents are included.** For agent integration, you can refer to Danzero (https://github.com/submit-paper/Danzero_plus) or the rule-based agent (https://gameai.njupt.edu.cn/gameaicompetition/guandan_machine_code/index.html) to implement your own."* |
| E9 | 社区在追问 GS2/SDMC 权重，**至今 open、0 条回复** | `.../issues?state=all` | **【一手】** HTTP 200 | issue #2 标题：*"Any plans to release the GS2 / SDMC checkpoints evaluated in the paper?"*，`"state":"open"`，`"comments":0`，`"created_at":"2026-08-26"`；正文：*"are there any plans to release the evaluated checkpoints for the learning-based agents reported in the paper — specifically GS2 and SDMC? Inference-only weights would be entirely sufficient"*，并复述 *"I read the answer in #1 that this repo intentionally ships the platform only and includes no built-in agents"* |
| E10 | 我**下载并解包** `guandan-java-1.0.0.jar`：38 条目 / 21 个 class，是 Netty WebSocket **对局服务器（裁判）**，无 agent、无权重 | 本地解包（raw 下载 81,294 B） | **【一手】** | `MANIFEST`: `Created-By: Maven JAR Plugin 3.4.1`, `Build-Jdk-Spec: 21`；class 清单全部属于 `com.guandan.{config, game.Class, game.cluster, game.game, utils, socket}`（AppConfig, ActionJudgment, CardInfo, Player, MessageQueue, WorkerManager, GameServer, Room, Constants, GameStatistics, SpecialCards, Utils, GuandanServer, Commands, NettyWebSocket*）；**权重类文件计数 = 0** |
| E11 | 我**下载并解包** `guandan-java/guandan-java-action.jar`：1147 条目，`com/guandan` 下**只有 9 个 class**，其余 1044 个是 Jackson/FastDoubleParser | 本地解包（raw 下载 2,268,631 B） | **【一手】** | `MANIFEST`: `Main-Class: com.guandan.engine.ActionBridgeMain`；`com/guandan` 全部内容：`ActionBridgeMain`(+`$Request`,`$WorkerResponse`)、`engine/ActionEngine`、`game/Class/ActionJudgment`、`game/Class/CardInfo`、`game/utils/{Constants,SpecialCards,Utils}`；**无 agent / 无 model / 无 policy / 无 mcts / 无 neural 类；权重类文件计数 = 0** |
| E11b | **我下载并扫描了 40.7 MB 的 `guandan.exe`**：它不是 Java 原生镜像，而是 **Node.js 单文件可执行（SEA）打包的 WebSocket 服务器**；且**同样不含任何 agent/权重标记** → 独立第三次确认"无 agent、无权重" | 本地下载 40,758,127 B 后做全量字节扫描 | **【一手】** | PE 头 `MZ`；内嵌源码路径全部形如 `C:\snapshot\GuanDan-sever\...`（注意官方目录名把 server 拼成了 `sever`），含 `app.jsa`、`socket/websocket.js`、`socket/msgHandler.js`、`socket/commands.js`、`game/game/gameSever.jsa`、`socket/messageQueue.jsa`、`node_modules/{express,ws,body-parser,serve-static,...}`；**0 命中**：`DanZero`/`danzero`、`SDMC`/`sdmc`、`q_network`、`.onnx`、`.ckpt`、`Rule One`、`rule_based`、`org.graalvm`、`com.guandan`、`NettyWebSocket`。`GS2` 命中 1 次 —— 二进制数据中的单次字节序列巧合，**不构成证据**。→ 该文件与 `guandan-java-1.0.0.jar` 是**两套不同的服务器实现**（Node vs Java） |
| E12 | 该 jar 是**规则裁决桥**（legal move 枚举 + 组合合法性），由 Python 侧通过 stdin/stdout JSON 驱动 | `raw.../guandan-java/engine/moves.py`、`engine/table.py`、`guandan-java/README.md` | **【一手】** HTTP 200 | `guandan-java/README.md`: *"This directory provides a **Python bridge to the Java rule engine**: `guandan-java-action.jar` computes legal Guandan moves"*；请求格式 `{"mode":"first","cards":[15 ints],"heartsNum":..,"currentRank":..}`；环境变量 `GUANDAN_JAVA_JAR` / `GUANDAN_JAVA_ACTION_CMD` / `GUANDAN_JAVA_MODE`(worker\|oneshot) / `GUANDAN_JAVA_CACHE_SIZE`(默认 20000) |
| E13 | **服务器与 action jar 里的 `ActionJudgment` 不是同一份构建**（两份已漂移的规则实现） | 本地 CRC 对比 | **【一手】** | `ActionJudgment.class`：server=36,231 B / action=34,713 B，**CRC 不同**；`Utils.class`：15,694 vs 8,822，CRC 不同；仅 `Constants.class`、`SpecialCards.class` CRC 相同 |
| E14 | **本机跑不了该 jar**：需 Java 17，本机是 Java 11 | 本机实测 | **【一手】** | class 头 `major=61`（=Java 17）for 全部 9 个 `com/guandan` 类；本机 `openjdk version "11.0.32"`；运行 `java -jar guandan-java-action.jar` 返回 rc=1，stderr：`java.lang.UnsupportedClassVersionError: com/guandan/engine/ActionBridgeMain has been compiled by a more recent version of the Java Runtime (class file version 61.0), this version of the Java Runtime only recognizes class file versions up to 55.0` |
| E15 | 论文宣称"7 个内置 agent"，与仓库实况**直接矛盾** | `https://arxiv.org/html/2602.00676v1`（**一手**）；`https://ar5iv.labs.arxiv.org/html/2602.00676`（**一手**，我下载了完整 HTML 295,214 B 并本地提取文本） | **【一手】** | §5 引言：*"OpenGuanDan incorporates **three learning-based agents** (developed using RL and game theory methods) and **four rule-based agents**, alongside comparative results."*；§5.2：*"In addition to the GuanDan simulator, OpenGuanDan provides a collection of built-in AI agents... **This repository includes both learning-based and rule-based agents.**"*；§5.2 末：*"OpenGuanDan includes four rule-based agents released from a Chinese GuanDan AI competition, referred to as **Rule One through Rule Four**."* |
| E16 | 官方竞赛规则型 bot 原始发布页**取不到** | `https://gameai.njupt.edu.cn/gameaicompetition/guandan_machine_code/index.html` | **未能取到** | HTTP **403**，正文：`禁止访问 / 您的访问请求已被拦截` |

### 2.3 论文给出的强度参照（可用于定位"公开最强"到底多强）

| # | 结论 | 来源 | 取证 | 原文片段 |
|---|---|---|---|---|
| E17 | 论文成对评测：每组 **1000 局**，学习型内部排序 **GS2 > SDMC > DanZero** | 同 E15，Table 1 | **【一手】**（本地提取全文 HTML） | §6.1：*"For each agent pair, we conduct **1000 games**"*；Table 1 关键数字：**GS2 vs SDMC 56.7%**、GS2 vs DanZero 62.0%、**SDMC vs DanZero 57.6%**、DanZero vs GS2 38.0%、DanZero vs SDMC 42.4% |
| E18 | 学习型对规则型碾压，但**没有任何 agent 达到超人** | 同 E15，Table 1/2 | **【一手】** | §6.1：*"their win rates exceed 80% against Rule One and Two, and 90% against Rule Three and Four"*；§6.2 / Table 2（人类对战，16 名志愿者 8 队）：**GS2 42.5% (45/106)、SDMC 39.6% (42/106)、DanZero 34.3% (35/102)**；*"**None of the evaluated agents achieves an overall win rate above 50%**"*；*"DanZero... only 21.9% against advanced players, indicating that it **fails to consistently outperform even beginner-level human players**"* |
| E19 | DanZero 训练成本（解释为何"抄权重"比"自己训"划算） | 同 E15，§5.2 | **【一手】** | *"Empirically, DanZero achieves competitive performance on a normal server after approximately **30 days of training**."* |
| E20 | 仿真吞吐（仅服务器裁判能力，与 agent 无关） | 同 E15，§5.1 | **【一手】** | *"a throughput of approximately **25 million steps per hour** across 10 parallel environments on a 24-core Intel Core i9-13900K CPU (3.00GHz)"* |

### 2.4 替代锚点：DanLM / FableDan / Danzero_plus / DouZero / Botzone

| # | 结论 | 来源 URL | 取证 | 原文片段 |
|---|---|---|---|---|
| E21 | **DanLM 有明确 license**：Apache-2.0 **+ 非商业附加条款** | `https://api.github.com/repos/dashidhy/DanLM`（`"license":{"key":"other","spdx_id":"NOASSERTION"}`）；`https://raw.githubusercontent.com/dashidhy/DanLM/main/LICENSE`（11,709 B） | **【一手】** | LICENSE 原文含 *"10. Additional Terms — **Non-Commercial Use Restriction**"*：*"The Work and any Derivative Works may only be used for non-commercial purposes. 'Non-commercial purposes' include academic research, personal use, educational use, and evaluation purposes."*；README：*"Apache License 2.0 with additional non-commercial restriction"* |
| E22 | **DanLM 公开可下载权重**（含 ONNX，CPU 友好） | `.../contents/ckpts/DanLM_v1`、`.../contents/ckpts/DanZero_v3_rep_v1t`、tree | **【一手】** | `ckpts/DanLM_v1/dansformer_v1_best_eval.pt` = **47,446,623 B**；`ckpts/DanZero_v3_rep_v1t/best_eval_001.pt` = **31,155,443 B**；`ckpts/DanZero_v3_rep_v1t/v3_rep_v1t_best_eval_001_int8.onnx` = **2,614,759 B**；`ckpts/DanZero_v3/v3_default_param_cycle000007000_int8.onnx` = **2,411,495 B** |
| E23 | **DanLM 引擎/评测器只有 macOS ARM64 + py3.12 的编译产物，没有源码** → 本机 Windows 无法运行其 harness | `.../git/trees/main?recursive=1` | **【一手】** | `danzero/engine/{actions,cards,game,tribute}.cpython-312-darwin.so`、`danzero/encoding/{encoder,encoder_v1,tokenizer}.cpython-312-darwin.so`、`danzero/model/{network,transformer}.cpython-312-darwin.so`、`danzero/eval/{agents,baseline_adapter,evaluator}.cpython-312-darwin.so` —— **上述目录下无任何 `.py`**；README 要求：*"Python 3.12 / **macOS ARM64 (Apple Silicon)**"* |
| E24 | 其评测 CLI 依赖这些编译模块（因此不可移植） | `raw.../scripts/evaluate.py` | **【一手】** | `from danzero.eval.agents import create_agent` / `from danzero.eval.evaluator import evaluate`；参数 `--model-b bot:<name>` 支持外部 bot |
| E25 | **16 个官方竞赛 bot 以纯 Python 源码形式附带**（这是最实用的资产） | tree + `.../contents/baselines` | **【一手】** | 16 个目录：`1st-lalala`、`2nd-egg-pancake`、`2nd-flush-bomb`、`2nd-no-ai`、`3rd-chick-squad`、`3rd-ez`、`3rd-hulalala`、`fin-caiji`、`fin-egg-expert`、`fin-go-go-go`、`fin-guanglan-iot`、`fin-honest-seu`、`fin-njupt-guandan-ai`、`fin-xishang-tech`、`part-369`、`part-youre-right`；每目录为 `.py`（如 `fin-njupt-guandan-ai/action.py` 10,052 B、`lxw/action.py`、`state.py`） |
| E26 | 这些 bot 在比赛中因 bug 被严重低估，DanLM 已修复 | `raw.../README.md` | **【一手】** | *"**Key finding: competition rankings do NOT reflect actual bot strength.** Many bots have critical bugs... For example, njupt-guandan-ai only won a consolation prize due to a None-check bug causing **~49% of games to crash** — but it is actually the strongest bot after the fix. We fixed all bots one by one and evaluated against their bug-free versions."* |
| E27 | DanLM 已发布"这些 bot vs DanZero/DanLM"的对照数字（可当参考基线） | `raw.../README.md` | **【一手】** | 单局胜率（1000 局 seed=42）：DanLM vs DanZero **65.1%**、vs DanZero V1T **59.6%**、vs njupt-guandan-ai **81.9%**、vs egg-pancake 85.9%；整局胜率：DanLM vs DanZero **97.5%**、vs DanZero V1T 74.9% |
| E28 | **FableDan 有明确 license**（Apache-2.0 + 非商业）且**纯 Python 可移植** | `https://api.github.com/repos/lrx0716/FableDan`；`raw.../LICENSE`(11,057 B)；`raw.../README.md` | **【一手】** | LICENSE：*"This software is licensed under the Apache License, Version 2.0... WITH THE FOLLOWING ADDITIONAL RESTRICTION: The Software is free for academic research and personal, non-commercial use."*；tree 全部为 `.py`：`fabledan/{cards,combos,engine,encode,model_np,model_torch,train,train_demo,train_fast,agents,evaluate,ring}.py`、`botzone/{bot_fabledan,local_judge,pack_bot}.py`、`tests/test_all.py` |
| E29 | FableDan **不含权重**，需自训 | `raw.../README.md` | **【一手】** | *"Trained weights, checkpoints, packaged zips, and reference papers are **not** tracked in git (see `.gitignore`). Train your own with the commands below."* |
| E30 | FableDan 推理为**纯 NumPy、零重依赖、CPU 可跑** | `raw.../README.md` | **【一手】** | *"Inference is a **pure-NumPy reimplementation** (`fabledan/model_np.py`)... deployment has **zero heavy dependencies**"*；*"Python 3.10+ is recommended... all inference run fine on **CPU**"*；*"Measured single-decision inference is **~20–40 ms**"* |
| E31 | FableDan 附带本地裁判与 Botzone 协议实现（可做规则差分与对手桥接） | tree + README | **【一手】** | `botzone/local_judge.py`(11,112 B) —— *"Local Botzone judge simulator for protocol/legality testing"*；`fabledan/combos.py`(13,595 B) *"Move enumeration (incl. wildcard 配子 usage), beats(), claim parsing"*；`fabledan/engine.py`(9,015 B) *"Single-round engine: deal/tribute/return/resist/接风/double-down"* |
| E32 | **Danzero_plus 公开 DanZero 权重，但无 license** | `https://api.github.com/repos/submit-paper/Danzero_plus`；tree | **【一手】** | `"license":null`；`actor_torch/q_network.ckpt` = **5,368,401 B**（同一 blob sha `422b7a5...` 在 `actor_torch/`、`wintest/danzero/`、`wintest/torch/` 三处重复）；另有 `danserver` = 7,462,240 B（同一 sha 三处重复，为编译版仿真器）；tree 中**无 LICENSE 文件** |
| E33 | **DouZero 是斗地主、不是掼蛋**；其预训练权重**不在仓库内** | `https://api.github.com/repos/kwai/DouZero`；tree | **【一手】** | `"license":{"spdx_id":"Apache-2.0"}`，4666 star；tree 中 `baselines/put_pretrained_models_here` 为 **0 字节占位文件** → 权重需另行下载；游戏为 DouDizhu（3 人），与掼蛋（4 人 2 队、级牌/配子/进贡）规则差异大 → **只能借鉴方法（DMC 自对弈），不能充当掼蛋强度锚点** |
| E34 | **Botzone 掼蛋天梯是公开的、真正的强度锚点**（含 Elo 与已知名次） | `https://en.botzone.org.cn/game/ranklist/65490c16ec1ab1389702dced` | **【一手】** HTTP 200 | 榜单共 3 页 × 30 名，按 Elo：**#1 `miai` 1300.44**（描述 `https://guandan.miai.moe`）、#2 `dmc` 1254.47、**#9 `DanLM` 1178.45**、**#19 `FableDan` 1143.46**；页面提供 **Local AI** 功能（*"Local AI allow program on your own computer to make decisions for you"*，需 `level 1 or further`，用 Connection URL + secret key 以 HTTP GET 交互） |
| E35 | 本机环境（决定所有工作量估计的前提） | 本机实测 | **【一手】** | CPU **AMD Ryzen 9 5950X 16 核 / 32 线程**；C: 剩余 **118 GB**；**Python 3.11.9**；**仅 JDK 11.0.32**（`JAVA_HOME=C:\Program Files\Eclipse Adoptium\jdk-11.0.32.9-hotspot\`），无第二个 JDK |

---

## 三、三个场景的最小可行路径

### 场景 a：外部强度锚点

**先说结论：原设想（跑 OpenGuanDan 自己的 agent 锦标赛，再拿我们的模型去比）在 OpenGuanDan 上不可行——它没有 agent（E8、E10、E11），也没有权重（E2、E8、E9）。**

替代方案分三档，按性价比排序：

#### A1（推荐，先做这个）：用 DanLM 附带的 16 个纯 Python 竞赛 bot 当外部对手
**这不是"公开最强锚点"，但它是唯一能立刻在 Windows/CPU 上跑起来的"非我方模型"对手集合**，能让 Eval Lab 立刻停止纯内部。

步骤：
1. 只 clone DanLM 的 `baselines/` 子树（或用 GitHub API 逐文件拉取），落到**项目外的临时/工具目录**，不要污染 `guandan/`。
2. 逐个 bot 读懂入口约定：每个目录的 `action.py` + `state.py`（+ 有的有 `utils.py`/`mysolve.py`/`passive.py`）。这些 bot 原本跑在 Botzone/竞赛 JSON 协议上，自带状态跟踪。
3. 写一个**单向适配器**：把我们的 `PlayerView` → 这些 bot 期望的 request 字典；把它们的返回（出牌意图/索引）→ 我们的 `List[Card]`。
4. 在 `guandan/ai/registry.py` 注册为外部对手（只读、不参与 config 权重），并给 `eval.js` 的 `MODEL_PARAMS` 补 UI 元数据（按 AGENTS.md 的既有约定）。
5. 用**固定 seed + 固定牌局**跑 500–1000 局，拿到"我方 MC vs bot_i"的胜率与 Wilson CI。
6. 交叉参照 DanLM README 已发布的 bot 对照表（E27）做**弱排序**校准——注意 DanLM 的数字来自它自己的引擎与它自己的 deal 分布，与我们不同引擎、不同发牌，只能给方向不能给等号。

**工作量：1.5–3 人日**（16 个 bot 里预计有 3–6 个状态语义对不上，需要逐个调；`fin-njupt-guandan-ai` 是已知最强，优先做）。
**最大风险：** bot 的 `state.py` 自带的规则假设与我们的引擎不一致（尤其是**配子/级牌**与**接风**判定），会出现"它在它的世界里合法、在我们的世界里非法"的假分歧。缓解：适配器里对非法返回做兜底（回退 PASS）并计数，把"非法率"当作独立指标报出来——这本身也是我们引擎的一个信号。

#### A2：把 Botzone 天梯当黑盒锚点
步骤：注册账号 → 打包一个 Botzone 格式的 bot（FableDan 的 `botzone/pack_bot.py` 是现成模板，E31）→ 上传 → 用天梯 Elo 定位（E34 给出 miai 1300.44 / DanLM 1178.45 / FableDan 1143.46 的现成刻度）。或用 Local AI（本机程序决策）。
**工作量：** 打包+上传 **0.5 人日**；Local AI 需账号达 level 1 且有权限，**0.5–1 人日 + 未知审核**。
**最大风险：** 依赖联网与第三方账号；对手池随机、非确定性、不可复现；**天梯 Elo 不是可复现实验**，只能当"外部存在性证明"，不能当回归基线。

#### A3：真跑 DanZero / DanLM 权重
- **DanZero V1T ONNX（2.6 MB）** 是唯一现实候选：ONNX Runtime 跨平台、CPU 毫秒级。**但它的 964 维输入编码器只有 macOS `.so`（E23）**；`danzero/config_v3.py`（源码）只告诉我们 `representation: v0(567-dim) / v1t(964-dim)`、`input_dim: 567`、`network_hidden_sizes: (512,1024,512,1024,512)`（**一手**已读），**不含特征布局定义**。要接入必须照 DanZero 论文重实现 964 维编码。
- DanLM 的 47 MB transformer `.pt` 更依赖闭源的 `transformer.so` 架构定义，更难。

**工作量：** A3 需 **5–15 人日**且结果不确定（编码器重实现可能对不上）。
**最大风险：** 花了大力气接上，却发现"输入特征错位 → 模型输出垃圾"，而因为没有原编码器无法定位。**建议先花 ~2 小时**读 ONNX 的 input 定义 + DanZero 论文的编码章节，能明确写出 964 维布局再投入，否则放弃。
**补充：** 即便成功，DanZero 在论文里是**三个学习型 agent 里最弱的**，且对人类中级/高级只有 36.4%/21.9%（E18）——它是一个**容易被超过的锚点**，投入产出比不高。

---

### 场景 b：规则一致性校验

**好消息：OpenGuanDan 在这件事上形状最合适**——`guandan-java-action.jar` 就是纯粹的 legal-move 枚举器，且 `Table(deck_data=..., first_player=...)` 允许注入**固定的 108 张牌**（E12）。**坏消息：要装 JDK 17（E14），且无 license、规则是编译字节码（E2、E10）。**

#### B1（推荐）：FableDan 纯 Python 规则引擎做差分
步骤：
1. 取 FableDan 的 `fabledan/cards.py`、`combos.py`、`engine.py`（+ `botzone/local_judge.py`）到项目外工具目录。
2. 写一个**共享牌局生成器**：用我们的 `Card.from_id(0..107)` 语义生成 108 张牌 → 映射成 FableDan 的 Botzone id 0..107（两边都是双副 54 张，映射可一一对应）。
3. 对 N 个随机牌局 × 每个决策点，**双向 diff 合法动作集合**：把"同一手牌 + 同一 greaterAction + 同一级牌"喂给两边，比较 legal set。
4. 分类分歧：① 我方多出（我方漏判约束/误判配子）② 对方多出（对方宽松）③ 组合类型/牌型判定不同 ④ **比较关系 `beats()` 不同**（最危险，直接影响胜负）。
5. 对每个分歧人肉裁定谁对（对照论文 §3.1 的规则描述，E15），固化成我们的 pytest 用例。
6. 单独专项覆盖：进贡/还贡/抗贡（含双下两贡的牌大小排序决定首出）、级牌升级（+1/+2/+3）、A 级卡 3 次回落 2、配子（红桃级牌）单独出时按普通牌算、同花顺与炸弹的跨档比较。

**工作量：** 起步 **0.5–1 人日**跑通差分脚本；之后每轮发现分歧的裁定是持续成本。
**最大风险：** **把第三方实现当 ground truth 是方法论错误**——FableDan 也是"被广泛测试但可能有 bug"的业余项目（它自己的 README 就这么说）。差分只能**暴露分歧**，不能**判定对错**；裁定必须回到规则文本/人工。所以它的价值是"提高发现我们 bug 的概率"，不是"给出正确答案"。

#### B2：OpenGuanDan action jar 做第二/第三参考（需先装 JDK 17）
步骤：装 JDK 17（Temurin，约 180 MB）→ 设 `GUANDAN_JAVA_JAR` 指向 `guandan-java-action.jar` → 复用其 `engine/moves.py` 的 `_hand_int()` 编码（我已读到源码，E12）把我们的手牌编码成 15 槽 suit-bitmask → 调 `parse_first_action` / `parse_second_action` 拿 `action_list` → 与我们的 `candidate_enum` 做 diff。
**注意一个坑（我实测发现）：** 服务器 jar 与 action jar 里的 `ActionJudgment.class` **CRC 不同**（E13），即官方自己存在两份漂移的规则实现；不要假设"它们内部一致"。
**顺带发现（影响 B2 的价值判断）：** OpenGuanDan 实际附带**三套互不相同的裁判实现**——Java Netty 服务器（`guandan-java-1.0.0.jar`）、Node.js SEA 服务器（`guandan.exe` / `guandan-linux`）、Java action bridge（`guandan-java-action.jar`）。听起来像"三个独立参考"，但：① 我已实测两个 Java jar 里的 `ActionJudgment.class` **CRC 不同**（E13），说明官方自己就在漂移；② Node 版只有 V8 字节码（`app.jsa`），**既读不到源码也无法比对**。所以真正可用的只有 action bridge 这一套（外加 Python 侧 `Table`）——**不要把它当成"三份独立证据"来用。**

**工作量：** **1–2 人日**（含装 JDK、写编码映射、处理 `indexRange`/action 三元组格式）。
**最大风险：** ① 无 license，不宜把 jar 或其产物纳入仓库分发，只能本机私有验证；② 出分歧时读不到 Java 源码，只能靠反编译或猜测；③ 额外引入 JDK 依赖与一个 2.2 MB 不透明二进制。

---

### 场景 c：直接部署一个他们的 agent 作为 Eval Lab 对手

**OpenGuanDan：不可行**（无 agent，E8/E10/E11）。
**最可能"无需 GPU 重训即可跑"的候选，按可行性排序：**

| 候选 | 需要 GPU？ | 需要权重？ | 本机可跑？ | 桥接形态 |
|---|---|---|---|---|
| **16 个竞赛 rule-based bot**（DanLM `baselines/`，纯 Python 源码） | 否 | 否 | **是** | **进程内适配器**（`PlayerView` ↔ bot request dict） |
| **DanZero V1T ONNX**（2.6 MB） | 否（CPU 毫秒级） | **有** | 需先重实现 964 维编码器 | 进程内，onnxruntime |
| DanLM transformer `.pt`（47 MB） | 否（推理可 CPU，但慢） | 有 | 否（架构在 macOS `.so` 里） | 不可行 |
| OpenGuanDan 任何 agent | — | — | **不存在** | — |
| Danzero_plus `q_network.ckpt`（5.1 MB） | 否 | 有 | 可能（PyTorch，`model.py` 是源码） | 进程内，但需重实现其 567 维编码；且**无 license** |

**最小可行路径（推荐：先做第一行）：**
1. 取 `baselines/fin-njupt-guandan-ai/`（已知最强，E26）单个 bot 先做通。
2. 写 `guandan/ai/external/` 适配器，实现 `BaseAgent.choose_play(view) -> List[Card]`。
3. 状态对齐：把 `PlayerView` 的（我的手牌、各家剩余张数、已出牌、greaterAction、级牌、我方/对方级牌）灌进 bot 的 `state.py`；**关键**：确认 bot 的 seat/队伍约定（0/2 一队）与我们的 `player_id` 语义一致。
4. 非法返回兜底 + 计数（这是必须的，见 A1 风险）。
5. 在 Eval Lab 跑"我方 MC vs bot"与"我方 blind vs bot"两个对照，得到**第一个非内部锚点**。
6. 逐个扩到 16 个，形成小型外部天梯。

**工作量：** 单 bot 打通 **0.5–1 人日**；16 个全接入 **2–4 人日**。
**最大风险：** ① 这些 bot 是"规则型"、且论文显示学习型对规则型胜率 >80%（E18）——**赢了它们不能证明我们强**，只能证明"不是内部自嗨"。② 它们的 bug 修复版与原始竞赛版行为不同，若我们要与论文/竞赛数字对照需注意版本（E26）。③ 无 license 的候选（Danzero_plus、OpenGuanDan）不要入库。

---

## 四、"未能取到"的清单（明确说明）

| 目标 | 尝试过的 URL | 结果 |
|---|---|---|
| OpenGuanDan 的 GS2 / SDMC / DanZero 权重 | `https://github.com/GameAI-NJUPT/OpenGuanDan`、`.../releases`（`[]`）、`.../git/trees/main?recursive=1`（13 条目，无权重）、`.../guandan-java/guandan-java-action.jar` 与 `.../guandan-java-1.0.0.jar`（解包后权重文件计数=0） | **未能取到——确认不存在于仓库**。issue #2 追问后至今 0 回复（E9） |
| OpenGuanDan 的 7 个内置 agent（源码或二进制） | 同上两个 jar 的完整 class 清单；`guandan.exe`(40.7 MB) / `guandan-linux`(49.4 MB) 的存在性由 API 确认 | **未能取到——jar 内确认无 agent 类**；维护者书面确认无 agent（E8） |
| 官方竞赛规则型 bot 原始发布页 | `https://gameai.njupt.edu.cn/gameaicompetition/guandan_machine_code/index.html` | **未能取到**：HTTP **403**，`禁止访问 / 您的访问请求已被拦截`（E16）。**替代：** 同一批 bot 的**已修 bug 版本**在 DanLM `baselines/` 中可取得（E25） |
| 在**本机实际运行** OpenGuanDan 的 jar | `java -jar guandan-java-action.jar`（stdin 喂 JSON 请求） | **未能运行**：`UnsupportedClassVersionError`，需 JDK 17+，本机仅 Java 11（E14）。**我未安装 JDK 17**（属于系统级改动，超出本次授权范围） |
| `guandan.exe` 内部是否隐藏 agent/权重（怀疑性核查） | raw 下载 40,758,127 B 后做全量字节标记扫描 | **已完成，结果是否定的**：该文件是 **Node.js SEA**（`C:\snapshot\GuanDan-sever\*.jsa` + express/ws），`DanZero`/`SDMC`/`q_network`/`.onnx`/`.ckpt`/`Rule One`/`rule_based` **全部 0 命中** → 独立第三次确认"无 agent、无权重"（E11b）。**但**它也揭示：OpenGuanDan 实际附带**三套互不相同的裁判实现**（Java Netty 服务器、Node.js SEA 服务器、Java action bridge），而三者规则是否一致**未知**——我已实测其中两份 `ActionJudgment` 已漂移（E13），Node 版是 V8 字节码（`app.jsa`）**无法比对源码** |
| OpenGuanDan 论文 PDF 原文 | 未单独取（HTML 版与 ar5iv 镜像均已取到全文并本地提取，E15/E17/E18/E19/E20 全部来自一手全文） | 不需要 |
| miai（Botzone #1）的源码/权重 | `https://guandan.miai.moe`（返回页面标题 `Guan Dan · Miai`，为 JS 应用，未见开源仓库或权重下载） | **未能取到**：无公开代码/权重证据。其 Botzone 描述指向 `arXiv 2605.19235`，但我实际取到该论文后发现它是 **VRPO / GAE 方法论文（DouDizhu + HUNL）**，**不是掼蛋 agent 论文**——**不要把 miai 与该论文划等号** |

---

## 五、最终推荐

### 先做哪个：**场景 c 的第一行 + 场景 b 的 B1，两者并行**

**第 1 优先（立刻做，~2–3 人日）：把 DanLM 的 16 个竞赛 bot 接入 Eval Lab 作为外部对手。**
- 为什么是它：**唯一同时满足"纯 Python 源码 + 无 GPU + 无 JDK + 明确 license（Apache-2.0 + 非商业）+ 本机 Windows 立刻可跑"的公开掼蛋对手集合**（E25、E28、E35）。
- 直接收益：Eval Lab 从"纯内部"变成"有外部参照"，Elo/Wilson CI 第一次有了非我方模型的锚。
- 诚实的期望管理：这是**规则型**对手，论文显示学习型对规则型胜率 >80%（E18）。**赢它们只说明"我们不是自嗨"，不说明"我们强"。** 真门槛在 DanLM / FableDan / miai 那一档。

**第 2 优先（紧随其后，~1 人日）：场景 b 用 FableDan 的纯 Python 规则引擎做差分校验。**
- 为什么不用 OpenGuanDan 的 jar：省掉装 JDK 17、避开无 license、避开"读不到源码定位分歧"，且 FableDan 的 `combos.py`/`engine.py`/`local_judge.py` 是可读可调试的源码（E28、E31）。
- 期望管理：差分只**暴露分歧**，不**判定对错**；裁定必须回到规则文本（论文 §3.1 是很好的规则清单，E15）。

**第 3 优先（先花 2 小时做 go/no-go）：DanZero V1T ONNX（2.6 MB）作为"学习型对手"。**
- go 条件：能从 DanZero 论文 + ONNX 的 input 定义明确写出 964 维特征布局。不满足就**放弃**。
- 为什么放第 3：需要重实现闭源编码器（E23），且 DanZero 是论文里三个学习型中最弱、对人类中级只有 36.4%（E18）——**锚点价值低**。

### 不建议做的事

1. **不建议以 OpenGuanDan 为主线。** 它给不了 agent、给不了权重、没有 license、还需要额外 JDK。它唯一的价值（规则裁决）有更好的替代（FableDan，可读 + 有许可）。
2. **不建议为了 OpenGuanDan 去装 JDK 17 并把它的编译字节码当成长期依赖。** 若确实想要第二个规则参考，把它当**一次性的、本机私有的、不入库的**交叉验证工具。
3. **不要把 Danzero_plus 的 `q_network.ckpt`（无 license）或 OpenGuanDan 的任何产物并入仓库分发。** 若要用于本机私有评测，请你们自行做许可判断。
4. **不要指望 GS2 / SDMC 的权重会公开。** issue #2 至今 open 且 0 回复（E9）；论文里那 4 个 rule-based agent 也只存在于论文中。

### 战略提醒（与我们"做最好的"目标相关）

论文给出的刻度很重要（E18）：**公开最强的 GS2 对人类总胜率只有 42.5%，对中级/高级玩家低于 45%；没有任何 agent 超过 50% 对局胜率。** 同时 Botzone 天梯上已经有 Elo 1300 的 `miai`、1178 的 `DanLM`、1143 的 `FableDan`（E34）。
这意味着：
- **"超过 DanZero" 是个很低的门槛**，别把它当里程碑；
- 我们真正的、可复现的对手是**能在本机 CPU 上跑的 DanLM 那 16 个 bot**（第一步），以及**最终用 Botzone Elo 做外部定位**（第二步，若接受联网/账号约束）；
- 由于我们是 **CPU-only 且不做 GPU 训练**，最合理的定位不是"复现 DanLM 的训练规模"，而是**在推理/搜索侧做增强**——这恰好是我们现有旗舰 MC decider（determinized sampling + CRN）和 endgame exact solver 的强项：把已有的搜索能力接到一个**真正的公开对手**上，比再训一个网络更符合我们的约束。

---

## 附注：本次研究的一手取证操作记录（可复现）

```
# 仓库元数据与结构
GET https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan            -> 200 (license: null)
GET https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/languages  -> 200 {"Python":53155}
GET https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/git/trees/main?recursive=1 -> 200 (13 条目, truncated:false)
GET https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/releases   -> 200 []
GET https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/commits?per_page=100 -> 200 (1 commit, parents:[])
GET https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/branches   -> 200 [main]
GET https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/issues?state=all -> 200 (2 open issues)
GET https://api.github.com/repos/GameAI-NJUPT/OpenGuanDan/issues/1/comments -> 200 (5 comments, 维护者确认无 agent)

# 源码/文档（raw）
GET https://raw.githubusercontent.com/GameAI-NJUPT/OpenGuanDan/main/README.md            -> 200 (WebSocket 协议)
GET https://raw.githubusercontent.com/GameAI-NJUPT/OpenGuanDan/main/guandan-java/README.md -> 200 (规则桥说明)
GET https://raw.githubusercontent.com/GameAI-NJUPT/OpenGuanDan/main/guandan-java/engine/{__init__,environment,moves,table,types}.py -> 200
GET https://raw.githubusercontent.com/GameAI-NJUPT/OpenGuanDan/main/guandan-java/run_smoke.py -> 200

# 二进制（下载到 %TEMP%\ogd_study\ 后本地解包，未写入项目目录）
guandan-java-1.0.0.jar          81,294 B      -> zipfile: 38 条目 / 21 class / 0 权重
guandan-java-action.jar      2,268,631 B      -> zipfile: 1147 条目 / com.guandan 9 class / 0 权重
guandan.exe                 40,758,127 B      -> 全量字节扫描完成：Node.js SEA（C:\snapshot\GuanDan-sever\*.jsa + express/ws），agent/权重标记 0 命中

# 本机运行测试
java -version                                -> openjdk 11.0.32
java -jar guandan-java-action.jar            -> rc=1 UnsupportedClassVersionError (class file version 61.0 > 55.0)

# 论文全文（下载到 %TEMP% 后本地提取文本，绕过抓取长度截断）
https://arxiv.org/html/2602.00676v1          -> 200
https://ar5iv.labs.arxiv.org/html/2602.00676 -> 200, 295,214 B (本地提取 §5.2 / §6.1 / Table 1 / Table 2)

# 替代锚点
GET https://api.github.com/repos/dashidhy/DanLM                       -> 200 (license: NOASSERTION)
GET https://raw.githubusercontent.com/dashidhy/DanLM/main/LICENSE     -> 200 (Apache-2.0 + §10 非商业)
GET https://api.github.com/repos/dashidhy/DanLM/git/trees/main?recursive=1 -> 200 (引擎仅 macOS .so)
GET https://api.github.com/repos/dashidhy/DanLM/contents/{ckpts,ckpts/DanLM_v1,ckpts/DanZero_v3_rep_v1t,baselines} -> 200
GET https://raw.githubusercontent.com/dashidhy/DanLM/main/{README.md,scripts/evaluate.py,danzero/config_v3.py} -> 200
GET https://api.github.com/repos/lrx0716/FableDan/git/trees/main?recursive=1 -> 200 (纯 Python)
GET https://raw.githubusercontent.com/lrx0716/FableDan/main/{README.md,LICENSE} -> 200
GET https://api.github.com/repos/submit-paper/Danzero_plus/git/trees/main?recursive=1 -> 200 (q_network.ckpt 5,368,401 B, license null)
GET https://api.github.com/repos/kwai/DouZero/git/trees/main?recursive=1 -> 200 (权重不在仓库)
GET https://en.botzone.org.cn/game/ranklist/65490c16ec1ab1389702dced -> 200 (Elo 榜单 + Local AI)

# 失败项
GET https://gameai.njupt.edu.cn/gameaicompetition/guandan_machine_code/index.html -> 403 禁止访问
GET https://guandan.miai.moe -> 200 但仅为 JS 应用壳（标题 "Guan Dan · Miai"），无代码/权重
```
