> Historical snapshot from 2026-09-08, preserved unchanged below. Current architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); baseline and validation: [docs/RESEARCH_NOTES.md](docs/RESEARCH_NOTES.md#development-baseline-closure--2026-10-24).

# Guandan Intelligent · 当前状态

更新时间：2026-09-08T11:26:44+08:00
更新工具：dsh

## 当前目标

四阶段算法迭代（目标 `goal-cccb76ab`，DSH 会话）：阶段0 固化 Eval Lab 基线 → 阶段1 性能优化（rollout 提速 ≥2-3×）→ 阶段2 搜索强化（ISMCTS 多层树/对手视角/determinization 修复 + MC 方差缩减，旗舰胜率 +3pp）→ 阶段3 启发式与对手建模调参 → 阶段4 numpy 价值网络。计划已经用户批准。

## 当前阶段

阶段0 基线固化（运行中）+ 阶段1 性能优化（就绪待改）：blind/mc/ismcts round-robin（20 局/对，seed=4242）后台运行，预计 ~15:30 完成；阶段1 修改方案已按剖析证据定稿，等基线最后一对开池后即应用。

## 最近成果

- cProfile（线程内包裹 agent）定位真实热点：InformedScorer（rollout 内层）占 92%——`_player_can_beat` 630s/14.7M 次（每次重建 ComboFinder）、`_explain` 293s 纯调试开销、`_score`/`_explain` 重复计算 who ≈300s；ComboFinder.__init__ 17.6M 次/268s；is_wild 3.4 亿次。**RulesEngine 每步重建仅 1.9%，非热点，按证据从原计划剔除**。
- 行为保持验收门就绪：`tools/stage1_fixture.py` 固定种子+非绑定时限下 4 个决策用例快照已抓取（`tests/fixtures/stage1_analyze_fixture.json`，informed 内层）。
- 新增 `tools/stage1_verify.py`（对局复现参考值）、`tools/stage1_throughput.py`（初始牌局 ~3300 rollouts/sec 基准）、`tests/test_search_upgrade.py`（阶段2 验收测试，TDD 红）。

## 验证情况

- 文档记载通过：回归套件历史绿（未本轮重跑）。
- 本轮实际验证：剖析与快照工具均实测运行；单局耗时实测（blind 0.3s / vs-mc 740s / vs-ismcts 1599s）。
- 尚未验收：基线 round-robin（运行中）、阶段1 修改与提速复测、阶段1 fixture 对比。

## 下一步

1. 基线最后一对（mc vs ismcts）开池后应用阶段1 修改：InformedScorer finder/who 复用与 _explain 门控、is_wild 缓存、ComboParser 有界 parse 缓存、sampler 常量牌表。
2. 阶段1 验收：`stage1_fixture.py` 对比一致 → `stage1_throughput.py` 提速 ≥2×（真实 informed rollout 路径）→ pytest 全绿。
3. 阶段2：按 `tests/test_search_upgrade.py` 实现 ISMCTS 重构 + MC CRN。

## 待我处理

无

## 依据与入口

- [AGENTS.md](AGENTS.md)
- [README.md](README.md)
- 核对时 HEAD：`88bdabc59f1b`（2026-09-07）：test: seed config.json in tuner-apply test (round-4 audit acceptance)
- 本说明首次由项目总览整理；内容依据现有材料，不代表本轮重做了原项目验收。
