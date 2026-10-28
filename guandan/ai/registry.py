"""Unified AI model registry with schema-driven configuration.

All model definitions are here. SchemaBuilder generates JSON for the frontend.
Add a new model here → frontend auto-picks it up. Zero JS changes.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .agent import BlindAgent
from .external.danlm_bot import BOT_PROFILES, DEFAULT_BOT, SUPPORTED_BOTS
from .params import AIParams, DEFAULT_PARAMS as DEFA
from .schema import SchemaBuilder, ModelDef, Param
from .sampler import create_sampler


# ==================================================================
# Schema builder — models register themselves here
# ==================================================================

_builder = SchemaBuilder()

# --- Category: decider (outer layer, what players choose) ---
_dec = _builder.category("decider", "决策器", "玩家直接使用的决策模型")

_blind = _builder.model("decider", "blind", "Blind 盲评",
    description="只看自己手牌，按AIParams权重打分")
# Only genuine float-tunable AIParams fields belong here: log_level/log_*
# leaked in via to_dict() and showed up as fake "float" tuning knobs.
for k, v in DEFA.to_dict().items():
    if k.startswith("log_"):
        continue
    _builder.param(_blind, k, "float", v, label=k, step=0.5)
# Teaching hint for the cooperative-exit knob (the only AIParams field that
# is a MECHANISM rather than a weight on an existing term).
_builder.param(_blind, "partner_exit", "float", 0.0, label="协作出局(喂牌)",
               step=0.5,
               hint="只用公开手牌数：不压即将出完的队友、领出时喂低牌。"
                    "0=关闭(历史行为)。实测动机：双上率 1.4% vs 对手 30.4%")

_random = _builder.model("decider", "random", "Random 随机基线",
    description="从合法出牌中均匀随机选择（噪声下限）。任何模型若赢不过它，"
                "说明其选择不携带信息——那就不是“弱”，而是“噪声”，修法完全不同")
_builder.param(_random, "pass_prob", "float", 0.3, label="响应时随机过牌率",
               hint="仅用于随机基线：以该概率直接过牌，其余情况随机出牌")

# Defaults are the PANEL-VALIDATED flagship configuration (RESEARCH_NOTES
# 27.8: mc-fast-8, 6 significant gains / 0 regressions vs the 4-bot panel at
# n=48 paired seeds, L1 met). The historic defaults (inner=informed,
# num_samples=128) were neither: the informed rollout is significantly WORSE
# than fast/blind on response decisions (27.2) and 5x slower, and 128 samples
# only converge faster to the rollout's biased value (27.1).
_mc = _builder.model("decider", "mc", "MC 蒙特卡洛",
    description="CRN公共随机数：所有候选用同一组确定性采样做配对胜率比较，支持两阶段评审", is_mc=True)
_builder.param(_mc, "num_samples", "int", 8, label="采样次数",
               hint="8 = 面板验证配置 mc-fast-8；样本增多只收敛到 rollout 价值偏差，不提升")
_builder.param(_mc, "time_limit_ms", "int", 10000, label="时限(ms)")
_builder.param(_mc, "sampler", "select", "random", label="采样器",
               options={"random": "RandomSampler", "constrained": "ConstrainedSampler"})
_builder.param(_mc, "inner", "ref", "fast", label="内层模型", ref_category="inner_model",
               hint="fast = 面板 PASS 旗舰内层；informed 在响应决策上显著为害（27.2）")
_builder.param(_mc, "enumerator", "ref", "top_n", label="候选枚举", ref_category="enumerator")
_builder.param(_mc, "crn_enabled", "select", "True", label="公共随机数CRN",
               options={"True": "开", "False": "关"})
_builder.param(_mc, "two_stage", "select", "False", label="两阶段评审",
               options={"True": "开", "False": "关"})
_builder.param(_mc, "refine_top_k", "int", 8, label="精评候选数")
_builder.param(_mc, "selector", "select", "uniform", label="候选分配",
               options={"uniform": "均匀(每候选等样本)",
                        "sequential_halving": "Sequential Halving(淘汰半区)"},
               hint="SH 在两个基准上都略优但不显著（残局 regret −0.11 [-0.32,+0.04]），保持可选")
_builder.param(_mc, "reward", "select", "binary", label="模拟收益",
               options={"binary": "本轮胜负(0/1)",
                        "graded": "升级数差(真实收益)"},
               hint="实测：graded 在残局200点与中局48点上逐点与 binary 完全相同（近乎排序等价），无实际差异")
# Measured knobs that were previously unreachable from a saved config: the
# factory did not forward them, so setting them was a silent no-op (a whole
# external A/B run measured two identical arms before this was caught).
_builder.param(_mc, "fusion_depth", "int", 0, label="公共信息rollout层数",
               hint="实测中性偏负（中局 −0.003~−0.015），默认关闭")
_builder.param(_mc, "exact_below_cards", "int", 0, label="精确叶阈值(张)",
               hint="已否定：残局 regret 虽降（0.645→0.345），外部面板 vs njupt 48 配对种子 delta −2.1pp ns（0/48 vs 1/48，margin/levels 均更差），默认关闭")
_builder.param(_mc, "exact_time_limit_ms", "int", 2000, label="精确叶时限(ms)")

# IS-MCTS — baseline 1-level implementation + stage-4 rollout cutoff slot
# (multi-level rewrite measured 0-20 vs blind; see ismcts.py post-mortem).
_ism = _builder.model("decider", "ismcts", "IS-MCTS 树搜索",
    description="UCB 候选评审：对候选逐个胜率模拟，按访问次数选优（1 层 UCB，支持 rollout 截断启发式叶）", is_mc=True)
_builder.param(_ism, "max_iterations", "int", 500, label="最大迭代")
_builder.param(_ism, "time_limit_ms", "int", 10000, label="时限(ms)")
_builder.param(_ism, "ucb_c", "float", 1.4, label="UCB探索常数", step=0.1)
_builder.param(_ism, "rollout_depth", "int", 0, label="Rollout截断(0=到底)")
_builder.param(_ism, "sampler", "select", "random", label="采样器",
               options={"random": "RandomSampler", "constrained": "ConstrainedSampler"})
_builder.param(_ism, "inner", "ref", "informed", label="内层模型", ref_category="inner_model")
_builder.param(_ism, "enumerator", "ref", "full", label="候选枚举", ref_category="enumerator")

# LLM
_llm = _builder.model("decider", "llm", "LLM 大模型",
    description="Chat Completions 公共层；密钥仅在服务端通过环境变量解析。")
_builder.param(_llm, "provider", "select", "bai", label="服务",
               options={"bai": "B.AI", "deepseek": "DeepSeek 官方", "custom": "自定义"})
_builder.param(_llm, "model", "text", "", label="模型（空=服务默认）")
_builder.param(_llm, "api_base_url", "text", "", label="基础地址（空=默认）")
_builder.param(_llm, "api_key_env", "text", "", label="密钥环境变量名（非密钥）")
_builder.param(_llm, "reasoning_effort", "select", "high", label="推理档位",
               options={"high": "high", "low": "low", "max": "max", "none": "关闭"})
_builder.param(_llm, "mode", "select", "candidate", label="模式",
               options={"candidate": "候选模式(LLM选候选)", "free": "自由模式(LLM直接选牌)"})
_builder.param(_llm, "candidate_order", "select", "natural", label="候选排序",
               options={"natural": "自然顺序", "by_length_desc": "多牌优先"})
_builder.param(_llm, "max_candidates", "int", 200, label="最大候选数")
_builder.param(_llm, "temperature", "float", 0.6, label="温度", step=0.05)
_builder.param(_llm, "max_tokens", "int", 8192, label="最大输出Token")
_builder.param(_llm, "timeout_s", "float", 60.0, label="总预算(秒)", step=1.0)
_builder.param(_llm, "max_retries", "int", 1, label="重试(最多1次)")
_builder.param(_llm, "use_cache", "select", "True", label="已验证响应缓存", options={"True": "开", "False": "关"})
_builder.param(_llm, "fallback_agent", "select", "heuristic", label="降级策略",
               options={"heuristic": "HeuristicAgent", "mc": "MonteCarloAgent", "pass": "直接过牌"})

# DanLM external bots — vendored pure-Python competition bots driven through
# a process-internal protocol adapter. They are OPPONENTS, not members of our
# decider family: they see public information only, and every answer is
# re-validated by our own rules. See guandan/ai/external/danlm_bot.py.
_danlm = _builder.model("decider", "danlm-bot", "DanLM 外部规则 Bot",
    description="第三方规则型对手：DanLM 仓库 vendored 的竞赛 bot 纯 Python 源码，"
                "经进程内协议适配器接入。只喂公开信息（自己手牌 + 手牌数 + 桌面），"
                "返回值经本项目规则引擎复核，异常/越界/非法一律计数并安全回退。")
_builder.param(_danlm, "bot", "select", DEFAULT_BOT, label="上游 bot",
               options={bid: bid for bid in SUPPORTED_BOTS})
_builder.param(_danlm, "fallback", "select", "safe", label="回退策略",
               options={"safe": "非法则过牌/最小单张",
                        "pass": "非法则总是过牌"})

# --- Category: inner_model (MC simulation internal) ---
_inn = _builder.category("inner_model", "内层模型", "MC模拟内部使用，需完全信息")

_i_blind = _builder.model("inner_model", "blind", "Blind 盲评",
    description="与外部Blind相同，模拟内每步评分", needs_full_info=True)
for k, v in DEFA.to_dict().items():
    if k.startswith("log_"):
        continue
    _builder.param(_i_blind, k, "float", v, label=k, step=0.5)

_i_inf = _builder.model("inner_model", "informed", "Informed 控权评分",
    description="利用已知四家手牌，统一公式 informed 视野", needs_full_info=True)
for k, v in {"tempo_weight":5.0,"bomb_discipline":1.0,
             "team_support":1.0,"pass_threshold":0.0}.items():
    _builder.param(_i_inf, k, "float", v, label=k, step=0.5)

_i_fast = _builder.model("inner_model", "fast", "Fast 极速 rollout",
    description="最小可压/炸弹/过牌 + 最大非炸弹结构先出；比 informed 快一个量级以上",
    needs_full_info=True)
_builder.param(_i_fast, "bomb_vs_opponent", "select", "True",
               label="对手领出时用炸弹",
               options={"True": "开", "False": "关"})
_builder.param(_i_fast, "beat_over_teammate", "select", "min",
               label="队友领出时",
               options={"min": "仍最小可压", "pass_high": "高牌(≥K)改为过牌"},
               hint="实测响应价值更差（-0.125 vs min，bot 差距走阔至显著），默认 min")

_i_rnd = _builder.model("inner_model", "round", "Round 轮次评分",
    description="统一公式 blind 视野变体（保留对照）", needs_full_info=True)
for k, v in {"tempo_weight":8.0,"bomb_discipline":1.0,
             "team_support":1.0,"control_preservation":1.0,
             "pass_threshold":0.0}.items():
    _builder.param(_i_rnd, k, "float", v, label=k, step=0.5)

_i_ex = _builder.model("inner_model", "exact", "Exact 精确求解",
    description="≤6牌minimax穷举，无权重纯搜索", needs_full_info=True)
_builder.param(_i_ex, "max_depth", "int", 20, label="最大深度")
_builder.param(_i_ex, "max_cards", "int", 6, label="最大手牌数")

# --- Category: enumerator ---
_enu = _builder.category("enumerator", "候选枚举", "MC候选生成策略")

_full = _builder.model("enumerator", "full", "全面枚举",
    description="穷举所有同类型牌型+炸弹")

_mem = _builder.model("enumerator", "memory", "记忆感知枚举",
    description="根据过牌历史调整候选顺序")

_topn = _builder.model("enumerator", "top_n", "预筛TopN",
    description="预评分后取前N个候选")
_builder.param(_topn, "top_n", "int", 5, label="保留数")
# Pre-scoring must stay blind-only: informed/round would read all four real
# hands before opponent sampling, handing the outer MC perfect information.
_builder.param(_topn, "pre_scorer", "select", "blind", label="预评分器",
               options={"blind": "Blind"})


# ==================================================================
# Schema query
# ==================================================================

def get_schema() -> dict:
    return _builder.to_json()


# ==================================================================
# Default config (for new games)
# ==================================================================

DEFAULT_CONFIG = {
    "players": {p: {"decider": None, "params": {}} for p in range(4)},
    "decider": {
        "default_model": "mc",
        "model_params": {
            mid: {k: p.default for k, p in m.params.items()}
            for mid, m in _dec.models.items()
        },
    },
    "inner_model": {
        "model_params": {
            mid: {k: p.default for k, p in m.params.items()}
            for mid, m in _inn.models.items()
        },
    },
    "enumerator": {
        "model_params": {
            mid: {k: p.default for k, p in m.params.items()}
            for mid, m in _enu.models.items()
        },
    },
}


# ==================================================================
# Factory
# ==================================================================

def _make_inner_agent(inner_id: str, params: dict):
    params = _strip_bad_params(params)
    if inner_id == "informed":
        from .models.informed_scorer import InformedScorer
        return InformedScorer(**params)
    elif inner_id == "fast":
        from .models.fast_policy import FastRolloutPolicy
        return FastRolloutPolicy(**params)
    elif inner_id == "round":
        from .models.round_scorer import RoundScorer
        return RoundScorer(**params)
    elif inner_id == "exact":
        from .models.endgame_solver import EndgameExactSolver
        return EndgameExactSolver(**params)
    else:  # blind
        ai_fields = set(AIParams.__dataclass_fields__.keys())
        p = {k: v for k, v in params.items() if k in ai_fields}
        return BlindAgent(params=AIParams.from_dict(p) if p else DEFA)


def _strip_bad_params(params: dict) -> dict:
    """Drop null / non-finite values that sneak in through saved configs
    (the frontend's empty number inputs serialize as null)."""
    out = {}
    for k, v in (params or {}).items():
        if v is None:
            continue
        if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
            continue
        out[k] = v
    return out


def _to_int(params: dict, key: str, dflt: int) -> int:
    try:
        return int(params.get(key, dflt))
    except (TypeError, ValueError):
        return dflt


def _to_float(params: dict, key: str, dflt: float) -> float:
    try:
        return float(params.get(key, dflt))
    except (TypeError, ValueError):
        return dflt


def _to_bool(value, dflt: bool) -> bool:
    """Config values for boolean selects arrive as "True"/"False" strings,
    real bools, or None (missing) — normalize all three."""
    if value is None:
        return dflt
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def create_agent_for_player(config: dict, player_id: int):
    """Create outer agent from config."""
    player_cfg = config.get("players", {}).get(player_id, {})
    decider_id = player_cfg.get("decider") or config.get("decider", {}).get("default_model", "mc")
    params = _strip_bad_params(player_cfg.get("params") or {})
    # Merge with defaults
    defaults = config.get("decider", {}).get("model_params", {}).get(decider_id, {})
    params = {**_strip_bad_params(defaults), **params}

    if decider_id in ("mc", "ismcts"):
        sampler_id = params.get("sampler", "random")
        # MC's default inner is the panel-validated "fast" (RESEARCH_NOTES
        # 27.8: 6 significant gains / 0 regressions vs the 4-bot panel);
        # ISMCTS keeps its historic default.
        inner_id = params.get("inner", "fast" if decider_id == "mc"
                              else "informed")
        enumerator_id = params.get("enumerator", "top_n")

        inner_params = config.get("inner_model", {}).get("model_params", {}).get(inner_id, {})
        inner = _make_inner_agent(inner_id, inner_params)
        sampler = create_sampler(sampler_id)

        from .candidate_enum import create_enumerator, list_enumerators
        enum_kw = {}
        if enumerator_id == "top_n":
            enum_params=config.get('enumerator',{}).get('model_params',{}).get(enumerator_id,{})
            effective_enum={**enum_params,**params}
            enum_kw["top_n"] = _to_int(effective_enum, "top_n", 5)
            enum_kw["pre_scorer"] = effective_enum.get("pre_scorer", "blind")
        if enumerator_id not in list_enumerators():
            # A stale/typo'd enumerator id used to silently mean "full";
            # log it loudly and fall back so live games stay playable.
            # NOTE: the field must not be called ``message`` — GameLogger._emit
            # already takes a positional ``message``, so passing one raised
            # TypeError and the fallback itself crashed the agent build.
            from ..logging import ai_log
            ai_log(player_id, "config_warning",
                   detail=f"unknown enumerator {enumerator_id!r}, using full")
            enumerator_id = "full"
        enumerator = create_enumerator(enumerator_id, **enum_kw)

        if decider_id == "ismcts":
            from .ismcts import ISMCTSDecider
            try:
                return ISMCTSDecider(
                    sampler=sampler, inner=inner, enumerator=enumerator,
                    max_iterations=_to_int(params, "max_iterations", 500),
                    time_limit_ms=_to_int(params, "time_limit_ms", 10000),
                    ucb_c=_to_float(params, "ucb_c", 1.4),
                    rollout_depth=_to_int(params, "rollout_depth", 0),
                    config=config)
            except TypeError:
                # Signature fallback: an older ISMCTSDecider (e.g. during a
                # rollback) does not take the stage-2/4 keyword arguments.
                return ISMCTSDecider(
                    sampler=sampler, inner=inner, enumerator=enumerator,
                    max_iterations=_to_int(params, "max_iterations", 500),
                    time_limit_ms=_to_int(params, "time_limit_ms", 10000),
                    ucb_c=_to_float(params, "ucb_c", 1.4),
                    config=config)

        from .mc_decider import MCDecider
        return MCDecider(
            sampler=sampler, inner=inner, enumerator=enumerator,
            num_samples=max(1, _to_int(params, "num_samples",
                                       8 if decider_id == "mc" else 128)),
            time_limit_ms=_to_int(params, "time_limit_ms", 10000),
            crn_enabled=_to_bool(params.get("crn_enabled"), True),
            two_stage=_to_bool(params.get("two_stage"), False),
            refine_top_k=_to_int(params, "refine_top_k", 8),
            selector=str(params.get("selector") or "uniform"),
            reward=str(params.get("reward") or "binary"),
            fusion_depth=_to_int(params, "fusion_depth", 0),
            exact_below_cards=_to_int(params, "exact_below_cards", 0),
            exact_time_limit_ms=_to_int(params, "exact_time_limit_ms", 2000),
            config=config)
    elif decider_id == "random":
        # Noise floor. Without it there is no way to say whether a model's
        # choices carry information at all: a model that cannot beat picking
        # at random among its own candidates is not "weak", it is noise, and
        # the two need completely different fixes (section 20).
        from .agent import RandomAgent
        return RandomAgent(pass_prob=float(params.get("pass_prob", 0.3) or 0.3))
    elif decider_id == "llm":
        from .llm import LLMAgent, LLMConfig
        llm_fields = {f.name for f in LLMConfig.__dataclass_fields__.values()}
        llm_params = {k: v for k, v in params.items()
                      if k in llm_fields and v is not None}
        llm_params.pop("api_key", None)
        for key in ("use_cache", "track_tokens", "stream"):
            if key in llm_params and isinstance(llm_params[key], str):
                llm_params[key] = llm_params[key].lower() == "true"
        return LLMAgent(config=LLMConfig(**llm_params))
    elif decider_id == "danlm-bot":
        from .external.danlm_bot import DanLMBotAgent
        bot_id = str(params.get("bot") or DEFAULT_BOT)
        profile = BOT_PROFILES.get(bot_id)
        if profile is None or not profile.supported:
            # Same policy as a stale enumerator id: log loudly, keep the
            # game playable rather than 500-ing on a saved config.
            # NOTE: the log kwarg must not be named `message` — that name is
            # already taken by GameLogger._emit's 4th parameter (see the
            # identical pre-existing collision in the enumerator fallback).
            from ..logging import ai_log
            ai_log(player_id, "config_warning",
                   detail=f"danlm bot {bot_id!r} unavailable "
                          f"({getattr(profile, 'note', 'unknown id')}), "
                          f"using {DEFAULT_BOT}")
            bot_id = DEFAULT_BOT
        return DanLMBotAgent(bot=bot_id,
                             fallback=str(params.get("fallback") or "safe"))
    else:
        # Unknown decider id: keep the game playable, but SAY SO. This silent
        # fallback already cost real time — a benchmark labelled "informed"
        # (which is an inner-model id, not a decider id) ran BlindAgent, so two
        # lineups produced bit-identical results and it looked like a finding.
        if decider_id not in ("blind",):
            from ..logging import ai_log
            ai_log(player_id, "config_warning",
                   detail=f"unknown decider {decider_id!r}, using blind")
        return _make_inner_agent("blind", params)


def create_simulation_agent(config: dict, player_id: int = None):
    """Create inner simulation agent for MC rollouts."""
    decider_id = (config.get("players", {}).get(player_id, {}).get("decider")
                  if player_id is not None else None)
    decider_id = decider_id or config.get("decider", {}).get("default_model", "mc")

    if decider_id == "mc":
        defaults = config.get("decider", {}).get("model_params", {}).get("mc", {})
        inner_id = defaults.get("inner", "informed")
    else:
        inner_id = "blind"

    inner_params = config.get("inner_model", {}).get("model_params", {}).get(inner_id, {})
    return _make_inner_agent(inner_id, inner_params)
