# 掼蛋智能分析引擎

**掼蛋游戏引擎与 AI 决策实验室。** 可以人机对战、检查合法候选，并对比启发式、蒙特卡洛、ISMCTS 与可选大模型智能体。

[English](README.md) · [智能体源码](guandan/ai/) · [文档历史](docs/README-history.md)

![Guandan opening table](docs/showcase/gameplay-public-baseline.png)

*公开版本 `88bdabc` 的实际浏览器截图，使用程序发牌与本地盲评启发式智能体。原有调试视图显示全部手牌，未调用模型 API。[拍摄与复现](docs/showcase/README.md)。*

```mermaid
flowchart LR
    State[对局状态] --> View[玩家可见信息]
    View --> Legal[合法候选生成]
    Legal --> Agent[启发式 / MC / ISMCTS / LLM]
    Agent --> Gate[规则校验]
    Gate --> Table[Flask 对战桌]
    Agent --> Lab[Arena 与评估实验室]
```

*图示对应已有实现流程，不是游戏截图或基准测试结果。*

## 功能入口

| 区域 | 用途 |
|---|---|
| 对战桌 | 人机对战、提示、配置与出牌日志 |
| Arena | 在固定手牌和场景上比较智能体 |
| Eval Lab | 固定种子自对弈、历史、Elo、调参与回归工具 |
| AI 系统 | 分开管理玩家信息、合法候选、评分与决策策略 |

## 本机运行

新版大厅、牌桌和线上复盘通过独立数据预览。 [新版使用与当前计划](docs/ARCHITECTURE.md#product-v1)

需要 Python **3.11+**，在仓库根目录执行：

```bash
python -m pip install -r requirements.txt
start_web.bat
```

打开 `http://127.0.0.1:8766`，按 [网页入口](WEB_ENTRY.md) 兑换本机初始化邀请。普通算法不需要模型服务；大模型在个人设置明确选择站点额度或个人 Key。密钥、应用数据库和本机 `config.json` 不应进入 Git。

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

浏览器检查位于 `tools/`，已有 Playwright 环境与普通游戏运行分开。截图复用已有本机依赖，在隔离副本中仅运行启发式智能体，没有重跑 AI 基准。

## 线下录音复盘准备

已形成[录音导入与复盘设计](docs/ARCHITECTURE.md#offline-audio-review)，默认方案为**自然多人录音 → 语音模型／LLM 结合上下文和规则清洗、重建 → 自动复盘 → 必要时少量确认**。同桌知情同意后，按平常习惯打牌并保留原录音即可；无需规范喊牌、报固定格式、提前说明座次、拍照或先逐句核听。目前该自动处理入口仍待实现。

模型主动消歧、恢复漏报候选并串联局面，报告区分直接听到、推断与仍未知；关键问题可跳过，座次说明和已有照片仅为自愿增强。无法唯一确认的隐藏手牌不编造成事实，当时玩家视角与事后全知分析分开。外部模型与真人资料上传按实际授权处理，本轮未上传或购买服务。最小阶段与验收边界见[设计记录](docs/RESEARCH_NOTES.md#offline-audio-review-design)。

## 阅读源码

- `guandan/`：卡牌、组合、规则、状态、计分与进贡流程。
- `guandan/ai/`：玩家视角、候选枚举、评分及可插拔决策器。
- `guandan/arena/`、`guandan/eval/`：场景、自对弈、指标及实验工具。
- `guandan/service/`：认证、业务服务、调度、持久化与 `/api/v1`。
- `guandan/ui/web/`：过渡期网页及保留的研究 HTTP 适配器。
- `frontend/`：新版 React/TypeScript 网页，消费 `/api/v1`。
- `contracts/`：生成的 OpenAPI 3.1、算法目录及合成前端样例。
- [智能体源码](guandan/ai/)：新增算法前先核对玩家视角与决策接口。

## 状态与边界

项目是持续开发中的实验决策系统。具体规则变体和简化应对照所选赛事规则核验，旧说明中的“完整官方规则”不是认证；本机修正可能领先于公开快照。蒙特卡洛估计和 Elo 依赖种子、对手及预算，不表示已达到人类或竞技顶级水平。

邀请制服务提供独立练习、真人同桌和 AI 补位。Flask/Gunicorn 使用一个应用 worker，算法由有界工作进程计算；牌局持久化，重启暂停并保留座位，未完成付费请求不会自动重发。LLM 不可用时记录合法回退，不视为模型成功。

本机通过 Project Hub 启停；公网入口与验收边界见 [WEB_ENTRY](WEB_ENTRY.md) 和 [研究记录](docs/RESEARCH_NOTES.md#backend-contract-v2--2026-10-28)。旧 Python 模块入口只保留为兼容接口，不部署到公网。新客户端按 [OpenAPI](contracts/openapi.json) 接入；Opus 在后端验收后负责前端重建，现有网页继续使用。开发隔离与交接见 [架构 §12](docs/ARCHITECTURE.md#12-backend-contract-v2--modular-monolith)，公网 B.AI 真实链路验收继续延期。

## 来源与许可

原有历史与详细旧用法见 [文档历史](docs/README-history.md)。公开基线未声明仓库整体的开源许可证。`third_party/danlm_bots` 自带的来源和许可单独适用，不能据此推定整个仓库的许可。


默认 LLM 预设为 B.AI `deepseek-v4.1-flash`；游戏、竞技场和评测共用服务白名单及个人选择。游戏与竞技场提供固定局面的教练解释和追问。架构合同：[ARCHITECTURE](docs/ARCHITECTURE.md)。
