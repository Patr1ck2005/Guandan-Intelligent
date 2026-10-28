// ==================================================================
// Card utilities
// ==================================================================
const SC = {0:'♣',1:'♦',2:'♥',3:'♠',4:''};
const SN = {0:'C',1:'D',2:'H',3:'S',4:''};
const PN = {0:'你',1:'右家',2:'对家',3:'左家'};

function ac(c, cls, attrs) {
  if (!c) return '';
  const sc = c.is_joker ? (c.rank_name==='SJ'?'joker-black':'joker-red') : 'suit-'+(c.suit_name||SN[c.suit]||'');
  let h = `<div class="card${c.is_wild?' wild':''} ${sc}${cls?' '+cls:''}"`;
  if (attrs) h += ` ${attrs}`;
  h += `><span class="card-rank">${c.rank_name}</span><span class="card-suit-big">${SC[c.suit]||''}</span></div>`;
  return h;
}
function scs(cs) { return [...cs].sort((a,b)=>a.rank!==b.rank?b.rank-a.rank:(a.suit||0)-(b.suit||0)); }

// ==================================================================
// Resizable sidebars
// ==================================================================
let dragState = null;
document.addEventListener('mousedown', e => {
  if (!e.target.classList.contains('resize-handle')) return;
  e.preventDefault(); dragState = {el: e.target, x: e.clientX}; e.target.classList.add('dragging');
});
document.addEventListener('mousemove', e => {
  if (!dragState) return;
  const dx = e.clientX - dragState.x; dragState.x = e.clientX;
  const side = dragState.el.dataset.side;
  const target = document.getElementById(dragState.el.dataset.target);
  if (!target) return;
  let w = target.offsetWidth + (side==='right' ? dx : -dx);
  w = Math.max(180, Math.min(500, w));
  target.style.width = w + 'px';
});
document.addEventListener('mouseup', () => { if (dragState) { dragState.el.classList.remove('dragging'); dragState = null; } });

// ==================================================================
// Shared state
// ==================================================================
let scens = [], cats = [], allM = {}, schema = {};
let P = { cat:'deduction', sid:null, simId:null, simState:null, profs:[], res:[], selected:new Set(), running:false, abort:null };
let T = { cat:'sampling', sid:null, simId:null, simState:null, profs:[], res:[], debug:false, persps:{}, persp:0, running:false, abort:null };
const CCN = {deduction:'确定推演',sampling:'不确定采样',endgame:'残局求解',opening:'开局评估'};

// ==================================================================
// Model algorithm descriptions and parameters
// ==================================================================
const MODEL_INFO = {
  fast: {
    name: 'Fast 极速 rollout',
    desc: '面板 PASS 旗舰内层（27.8）：最小可压→对手领出时炸弹→过牌；领出最大非炸弹结构。比 informed 快 5x。',
    flow: `应答：最小可压（memoised pick_response）
  → 压不过且是对手领出：出一枚炸弹
  → 否则过牌
领出：点数直方图上的最大安全非炸弹结构
（连对≥3对 → 三带二 → 顺子5 → 对 → 单小；
  结构不含级牌与王，保证逐个可解析）
rollout 只需要 argmax 动作，不需要逐候选打分——
这就是它比 informed 快约 5 倍的原因。`,
    params: [
      {key:'bomb_vs_opponent', label:'对手领出时用炸弹', type:'select', dflt:'True', opts:{'True':'开','False':'关'}},
      {key:'beat_over_teammate', label:'队友领出时', type:'select', dflt:'min', opts:{min:'仍最小可压',pass_high:'高牌(≥K)改为过牌'},
       hint:'实测响应价值更差（-0.125 vs min），默认 min'},
    ]
  },
  informed: {
    name: 'Informed 控权评分',
    desc: '统一公式 informed 视野：已知四家手牌，固定子结构 × 3 个权重旋钮。',
    flow: `统一打分公式（ai/unified_scorer.py）：
score = W.tempo × 轮次节省(精确计数)
      + W.bomb × 炸弹结构(首发-5 / 浪费-4)
      + W.team × 团队结构(无人能压+8 / 队友可接+2 / 对手压制-3)
过牌：队友可接+3 / 本队控权+2（同一 W.team 缩放）
三个旋钮缩放各自子结构的强度；结构本身固定。`,
    params: [
      {key:'tempo_weight', label:'节奏权重', type:'float', dflt:5.0, step:0.5},
      {key:'bomb_discipline', label:'炸弹纪律', type:'float', dflt:1.0, step:0.5},
      {key:'team_support', label:'团队强度', type:'float', dflt:1.0, step:0.5},
      {key:'pass_threshold', label:'过牌阈值', type:'float', dflt:0.0, step:0.5},
    ]
  },
  round: {
    name: 'Round 轮次评分',
    desc: '统一公式 blind 视野变体（保留对照，语义已重定基线）。',
    flow: `与 Blind 同公式同结构，仅默认节奏权重不同。
保留为非默认内层模型，供研究对照。`,
    params: [
      {key:'tempo_weight', label:'节奏权重', type:'float', dflt:8.0, step:0.5},
      {key:'bomb_discipline', label:'炸弹纪律', type:'float', dflt:1.0, step:0.5},
      {key:'team_support', label:'团队强度', type:'float', dflt:1.0, step:0.5},
      {key:'control_preservation', label:'控制牌保护', type:'float', dflt:1.0, step:0.5},
      {key:'pass_threshold', label:'过牌阈值', type:'float', dflt:0.0, step:0.5},
    ]
  },
  exact: {
    name: 'Exact 精确求解',
    desc: '终局(≤6张)极小化极大搜索。穷举所有可能的出牌序列，找理论最优解。无权重，纯计算。',
    flow: `1. 检查手牌总数：≤24张（每家≤6）才可求解
2. 生成候选牌型（同Informed）
3. 对每个候选（含过牌），递归极小化极大搜索：
   · 己方出牌后，轮到下一家
   · 己方队伍节点：选最大收益
   · 对手队伍节点：选最小收益（对我们最不利）
   · 终局条件：≥3人完成 → 根据名次判定胜负
   · 搜索深度限制：max_depth（默认20）
   · 超时保护：time_limit_ms
4. 返回每个候选的理论精确值（归一化到0-1）
5. 选最高分候选`,
    params: [
      {key:'max_depth', label:'最大搜索深度', type:'int', dflt:20, step:1},
      {key:'max_cards', label:'最大手牌数', type:'int', dflt:6, step:1},
      {key:'time_limit_ms', label:'超时限制(ms)', type:'int', dflt:20000, step:1000},
    ]
  },
  blind: {
    name: 'Blind 盲评',
    desc: '统一公式 blind 视野：estimate_rounds 节奏估计 + 公共信息团队/控制结构，6 旋钮（+1 协作机制旋钮）。',
    flow: `统一打分公式（ai/unified_scorer.py）：
score = W.tempo × 轮次节省(estimate_rounds估计 + 小额利用率)
      + W.bomb × 炸弹结构(首发-5 / 浪费-4 / 炸对炸+2)
      + W.team × 团队结构(送牌/压牌/护头游/tracker掩护)
      + W.control × 控制结构(Joker/级牌/K+首发惩罚)
过牌：最优分 < pass_threshold → 过牌（盲评模拟带随机过牌机制）`,
    params: [
      {key:'tempo_weight', label:'节奏权重', type:'float', dflt:8.0, step:0.5},
      {key:'bomb_discipline', label:'炸弹纪律', type:'float', dflt:1.0, step:0.5},
      {key:'team_support', label:'团队强度', type:'float', dflt:1.0, step:0.5},
      {key:'control_preservation', label:'控制牌保护', type:'float', dflt:1.0, step:0.5},
      {key:'pass_threshold', label:'过牌阈值', type:'float', dflt:0.0, step:0.5},
      {key:'sim_pass_prob', label:'模拟过牌机制', type:'float', dflt:0.15, step:0.05},
      {key:'partner_exit', label:'协作出局(喂牌)', type:'float', dflt:0.0, step:0.5,
       hint:'只用公开手牌数：不压即将出完的队友、领出时喂低牌、对手将出完时保牌权。'
           +'实测：对 fin-njupt 每局多赢 0.63 等级(显著)，但对 fin-caiji 双上率显著下降'
           +'(0.82→0.55) —— 不通用，故默认 0=关闭'},
    ]
  },
  random: {
    name: 'Random 随机基线',
    desc: '从合法出牌中均匀随机选择（噪声下限）。任何模型若赢不过它，说明其选择不携带信息——那不是“弱”，而是“噪声”，两者的修法完全不同。',
    flow: `1. 领出：ComboFinder.pick_lead() 随机取一个合法牌型
2. 响应：pick_response() 随机取一个能压过的牌型；
   以 pass_prob 概率直接过牌（默认 0.3）
3. 无合法响应时必定过牌
用途：作为 benchmark 的信息论下界——模型必须显著优于本基线，其选择才算含信息。`,
    params: [
      {key:'pass_prob', label:'响应过牌率', type:'float', dflt:0.3, step:0.05,
       hint:'仅用于随机基线：以该概率直接过牌，其余随机出牌'},
    ]
  },
  mc: {
    name: 'MC 蒙特卡洛',
    desc: 'CRN 公共随机数：所有候选用同一组确定性采样做配对胜率比较，支持两阶段评审。',
    flow: `1. 候选生成（由enumerator控制）：
   · full: 穷举所有合法牌型
   · top_n: 启发式预筛TopN
   · memory: 记忆感知排序
2. 构建一次确定性采样池（CRN）：num_samples 组对手手牌
3. 每个候选拿同一池逐组模拟，胜率 = wins / sims（配对比较降噪）
   · two_stage=true：先用 1/4 池粗筛全部候选，top refine_top_k 进全池精评
   · 过牌也是真实候选（模拟其胜率，不再恒为0）
4. 胜率排序 → 投票选出最优候选
5. 超时保护：time_limit_ms`,
    params: [
      {key:'num_samples', label:'采样次数', type:'int', dflt:8, step:1, hint:'8 = 面板验证配置 mc-fast-8（27.8）'},
      {key:'time_limit_ms', label:'超时限制(ms)', type:'int', dflt:10000, step:1000},
      {key:'sampler', label:'采样器', type:'select', dflt:'random', opts:{random:'Random 纯随机',constrained:'Constrained 约束'}},
      {key:'inner', label:'内层模型', type:'ref', dflt:'fast', refs:['fast','blind','informed','round','exact'], hint:'fast = 面板 PASS 旗舰内层；informed 在响应决策上显著为害（27.2）'},
      {key:'enumerator', label:'候选枚举', type:'ref', dflt:'full', refs:['full','top_n','memory']},
      {key:'crn_enabled', label:'公共随机数CRN', type:'select', dflt:'True', opts:{'True':'开','False':'关'}},
      {key:'two_stage', label:'两阶段评审', type:'select', dflt:'False', opts:{'True':'开','False':'关'}},
      {key:'refine_top_k', label:'精评候选数', type:'int', dflt:8, step:1},
      {key:'selector', label:'候选分配', type:'select', dflt:'uniform', opts:{uniform:'均匀(每候选等样本)',sequential_halving:'Sequential Halving(淘汰半区)'}, hint:'SH 两个基准都略优但不显著（残局 regret −0.11 [-0.32,+0.04]）'},
      {key:'reward', label:'模拟收益', type:'select', dflt:'binary', opts:{binary:'本轮胜负(0/1)',graded:'升级数差(真实收益)'}, hint:'实测 graded 与 binary 在残局200点/中局48点上逐点相同（近乎排序等价）'},
      {key:'fusion_depth', label:'公共信息rollout层数', type:'int', dflt:0, step:1, hint:'rollout 前 k 层改用公共信息策略；实测中性偏负，默认 0'},
      {key:'exact_below_cards', label:'精确叶阈值(张)', type:'int', dflt:0, step:4, hint:'剩余总牌数≤此值时用精确极小化极大代替 rollout；残局 regret 0.645→0.345（0=关）'},
      {key:'exact_time_limit_ms', label:'精确叶时限(ms)', type:'int', dflt:2000, step:500, hint:'单个精确叶搜索的墙钟上限'},
    ]
  },
  ismcts: {
    name: 'IS-MCTS 树搜索',
    desc: 'UCB 候选评审：对每个候选模拟计胜率，按访问次数选优。（1 层 UCB；多层重写经实测 0-20 负于 blind 后回退，详见 ismcts.py 复盘注记。）',
    flow: `1. 枚举根候选（由enumerator控制）并全部加入根节点
2. 循环 max_iterations 次（或超时）：
   a. 选择(Select): 按UCB公式挑一个候选子节点
   b. 模拟(Simulate): 用内层模型从该候选模拟至终局
   c. 回传(Backpropagate): 更新该候选的 wins/visits
3. 返回根候选的胜率统计
4. 选访问次数最多的候选作为推荐`,
    params: [
      {key:'max_iterations', label:'最大迭代', type:'int', dflt:500, step:50},
      {key:'time_limit_ms', label:'超时限制(ms)', type:'int', dflt:10000, step:1000},
      {key:'ucb_c', label:'UCB探索常数', type:'float', dflt:1.4, step:0.1},
      {key:'rollout_depth', label:'Rollout截断(0=到底)', type:'int', dflt:0, step:1},
      {key:'use_value_net', label:'价值网络叶估值', type:'select', dflt:'False', opts:{'True':'开','False':'关'}},
      {key:'sampler', label:'采样器', type:'select', dflt:'random', opts:{random:'Random 纯随机',constrained:'Constrained 约束'}},
      {key:'inner', label:'内层模型', type:'ref', dflt:'informed', refs:['blind','informed','round','exact']},
      {key:'enumerator', label:'候选枚举', type:'ref', dflt:'full', refs:['full','top_n','memory']},
    ]
  },
  top_n: {
    name: 'TopN 预筛枚举',
    desc: '预评分后取前N个候选，减少MC采样空间。',
    flow: `1. 用预评分器(pre_scorer)对所有候选打分
2. 取前 top_n 个候选返回`,
    params: [
      {key:'top_n', label:'保留候选数', type:'int', dflt:5, step:1},
      {key:'pre_scorer', label:'预评分器', type:'select', dflt:'blind', opts:{blind:'Blind'}},
    ]
  },
  'danlm-bot': {
    name: 'DanLM 外部规则 Bot',
    desc: '第三方外部对手：DanLM 仓库 vendored 的 16 个竞赛规则型 bot 纯 Python 源码，进程内协议适配器接入。',
    flow: `1. 用本项目的枚举器生成合法候选（只含自己手牌可打出的牌型）
2. 编码成竞赛协议消息（actionList / indexRange / handCards /
   curRank / greaterPos / greaterAction / publicInfo）
   —— 只有自己手牌、手牌数、桌面与公开历史，无对手牌面
3. 调用 vendored bot 的入口，取回 actionList 下标
4. 下标映射回本项目 Card 并过一遍 RulesEngine 复核
5. 异常 / 非整数 / 越界 / 条目被改写 / 复核非法 → 计数并安全回退
   （可过牌则过牌，否则出最小单张）
未接入：1st-lalala / 2nd-flush-bomb / 3rd-hulalala（需要竞赛 harness 的
rule_parse 记账）、2nd-no-ai（本身即随机）、3rd-chick-squad（上游缺
test.py）、3rd-ez / part-369（依赖 CWD 的 data1.txt）、fin-honest-seu（需
torch）。源码已全部 vendored 在 third_party/danlm_bots/。`,
    params: [
      {key:'bot', label:'上游 bot', type:'select', dflt:'fin-njupt-guandan-ai', opts:{
        'fin-njupt-guandan-ai':'fin-njupt-guandan-ai',
        'fin-xishang-tech':'fin-xishang-tech',
        'fin-caiji':'fin-caiji',
        'fin-go-go-go':'fin-go-go-go',
        'part-youre-right':'part-youre-right',
        '2nd-egg-pancake':'2nd-egg-pancake',
        'fin-egg-expert':'fin-egg-expert',
        'fin-guanglan-iot':'fin-guanglan-iot',
      }},
      {key:'fallback', label:'回退策略', type:'select', dflt:'safe', opts:{
        safe:'非法则过牌/最小单张', pass:'非法则总是过牌'}},
    ]
  },
  memory: {
    name: 'Memory 记忆感知枚举',
    desc: '根据过牌历史调整候选顺序，无额外参数。',
    flow: `1. 枚举所有合法候选
2. 根据历史过牌记录调整顺序（避免重复出已被压制的牌型）
3. 返回有序候选列表`,
    params: []
  },
  full: {
    name: 'Full 全面枚举',
    desc: '穷举所有同类型可出牌型+炸弹，无参数。',
    flow: `1. 枚举所有合法同类型跟牌
2. 附加炸弹选项
3. 返回完整候选列表`,
    params: []
  },
};

// ==================================================================
// Floating panel management
// ==================================================================
let _panelCtx = null;  // {tab:'P'|'T', profileIdx:number, modelId:string}

function _renderParamGrid(params, prof, prefix) {
  let html = '';
  for (const p of params) {
    const pkey = prefix ? prefix+'.'+p.key : p.key;
    const val = prof[pkey] !== undefined ? prof[pkey] : (prof[p.key] !== undefined ? prof[p.key] : p.dflt);
    // hint carries this knob's MEASURED verdict (including documented
    // negative results) so the panel teaches instead of just exposing knobs.
    const tip = p.hint ? ` title="${String(p.hint).replace(/"/g,'&quot;')}"` : '';
    if (p.type === 'text') {
      html += `<div class="param-row"><span class="pk">${p.label}</span><input type="text" value="${LLMUI.escape(val)}" onchange="updatePanelParam('${pkey}',this.value)"></div>`;
    } else if (p.type === 'select') {
      const opts = p.opts || {};
      html += `<div class="param-row"${tip}><span class="pk">${p.label}</span><select onchange="updatePanelParam('${pkey}',this.value)">`;
      for (const [v,label] of Object.entries(opts)) {
        html += `<option value="${v}"${String(val)===v?' selected':''}>${label}</option>`;
      }
      html += `</select></div>`;
    } else if (p.type === 'ref') {
      const refs = p.refs || [];
      const refLabels = {blind:'Blind',informed:'Informed',round:'Round',exact:'Exact',full:'全面枚举',top_n:'预筛TopN',memory:'记忆感知'};
      html += `<div class="param-row"${tip}><span class="pk">${p.label}</span><select onchange="updatePanelParam('${pkey}',this.value)">`;
      for (const r of refs) {
        html += `<option value="${r}"${String(val)===r?' selected':''}>${refLabels[r]||r}</option>`;
      }
      html += `</select></div>`;
    } else {
      const step = p.step || (p.type==='int'?1:0.5);
      html += `<div class="param-row"${tip}><span class="pk">${p.label}</span>`;
      html += `<button class="step" onclick="stepPanelParam('${pkey}',${-step})">−</button>`;
      html += `<input type="number" value="${val}" step="${step}" onchange="updatePanelParam('${pkey}',parseFloat(this.value))" id="pp-${pkey.replace('.','-')}">`;
      html += `<button class="step" onclick="stepPanelParam('${pkey}',${step})">+</button>`;
      html += `</div>`;
    }
  }
  return html;
}

function openModelPanel(tab, idx, modelId) {
  const info = MODEL_INFO[modelId];
  if (!info) return;
  _panelCtx = {tab, idx, modelId};

  const prof = (tab==='P'?P:T).profs[idx] || {};

  let html = `<h2>${info.name}<button onclick="closeModelPanel()">✕</button></h2>`;
  html += `<div style="color:#888;font-size:0.78em;margin-bottom:6px">${info.desc}</div>`;
  html += `<h3>算法流程</h3><div class="alg-flow">${info.flow}</div>`;
  html += `<h3>可调参数</h3><div class="param-grid">`;
  html += _renderParamGrid(info.params, prof, '');
  html += `</div>`;

  // For MC/ISMCTS, also show inner model and enumerator params
  if (modelId === 'mc' || modelId === 'ismcts') {
    const innerId = prof.inner || 'informed';
    const innerInfo = MODEL_INFO[innerId];
    if (innerInfo) {
      html += `<h3>内层模型: ${innerInfo.name} 参数</h3><div class="param-grid">`;
      html += _renderParamGrid(innerInfo.params, prof, 'inner');
      html += `</div>`;
    }
    const enumId = prof.enumerator || 'full';
    const enumInfo = MODEL_INFO[enumId];
    if (enumInfo && enumInfo.params && enumInfo.params.length) {
      html += `<h3>枚举器: ${enumInfo.name} 参数</h3><div class="param-grid">`;
      html += _renderParamGrid(enumInfo.params, prof, 'enumerator');
      html += `</div>`;
    }
  }

  html += `<div class="panel-actions">
    <button class="btn btn-gy btn-sm" onclick="resetPanelParams()">重置默认</button>
    <button class="btn btn-gn btn-sm" onclick="applyPanelParams()">应用</button>
    <button class="btn btn-gy btn-sm" onclick="closeModelPanel()">关闭</button>
  </div>`;

  document.getElementById('mdl-panel').innerHTML = html;
  document.getElementById('mdl-overlay').classList.add('on');
}

function closeModelPanel() {
  document.getElementById('mdl-overlay').classList.remove('on');
  _panelCtx = null;
}

function updatePanelParam(key, val) {
  if (!_panelCtx) return;
  const prof = (_panelCtx.tab==='P'?P:T).profs[_panelCtx.idx];
  if (!prof) return;
  // Handle dotted keys like "inner.round_weight"
  const parts = key.split('.');
  let target = prof;
  for (let i = 0; i < parts.length - 1; i++) {
    if (target[parts[i]] === undefined) target[parts[i]] = {};
    target = target[parts[i]];
  }
  target[parts[parts.length - 1]] = val;
}

function stepPanelParam(key, delta) {
  if (!_panelCtx) return;
  const prof = (_panelCtx.tab==='P'?P:T).profs[_panelCtx.idx];
  if (!prof) return;
  // Handle dotted keys like "inner.round_weight"
  const parts = key.split('.');
  let target = prof;
  for (let i = 0; i < parts.length - 1; i++) {
    if (target[parts[i]] === undefined) target[parts[i]] = {};
    target = target[parts[i]];
  }
  const lastKey = parts[parts.length - 1];
  // Find default from MODEL_INFO
  let dflt = 0;
  if (parts.length === 1) {
    dflt = MODEL_INFO[_panelCtx.modelId]?.params.find(p=>p.key===key)?.dflt || 0;
  } else {
    const subInfo = MODEL_INFO[parts[0]];
    if (subInfo) dflt = subInfo.params.find(p=>p.key===lastKey)?.dflt || 0;
  }
  const cur = target[lastKey] !== undefined ? target[lastKey] : dflt;
  target[lastKey] = Math.round((cur + delta) * 100) / 100;
  const inpId = 'pp-' + key.replace('.','-');
  const inp = document.getElementById(inpId);
  if (inp) inp.value = target[lastKey];
}

function applyPanelParams() {
  if (!_panelCtx) return;
  // Re-render profiles to show updated param preview
  if (_panelCtx.tab === 'P') renderProfsP(); else renderProfsT();
  closeModelPanel();
}

function _resetParamsForInfo(info, prof, prefix) {
  if (!info) return;
  for (const p of info.params) {
    const pkey = prefix ? prefix+'.'+p.key : p.key;
    const parts = pkey.split('.');
    let target = prof;
    for (let i = 0; i < parts.length - 1; i++) {
      if (target[parts[i]] === undefined) target[parts[i]] = {};
      target = target[parts[i]];
    }
    target[parts[parts.length - 1]] = p.dflt;
    const inpId = 'pp-' + pkey.replace('.','-');
    const inp = document.getElementById(inpId);
    if (inp) inp.value = p.dflt;
  }
}

function resetPanelParams() {
  if (!_panelCtx) return;
  const info = MODEL_INFO[_panelCtx.modelId];
  if (!info) return;
  const prof = (_panelCtx.tab==='P'?P:T).profs[_panelCtx.idx];
  if (!prof) return;
  _resetParamsForInfo(info, prof, '');
  // Also reset inner/enumerator params for MC/ISMCTS
  const modelId = _panelCtx.modelId;
  if (modelId === 'mc' || modelId === 'ismcts') {
    const innerInfo = MODEL_INFO[prof.inner || 'informed'];
    _resetParamsForInfo(innerInfo, prof, 'inner');
    const enumInfo = MODEL_INFO[prof.enumerator || 'full'];
    _resetParamsForInfo(enumInfo, prof, 'enumerator');
  }
}

// ==================================================================
// Init
// ==================================================================
async function init() {
  try {
    const llm = await LLMUI.ready;
    MODEL_INFO.llm = {name:'LLM 大模型', desc:'共用服务配置；空字段采用服务默认值。', flow:'合法候选 → LLM → 规则校验 → 必要时启发式回退', params:LLMUI.fields(llm)};
    const [mr, sr] = await Promise.all([fetch('/api/arena/models'), fetch('/api/arena/scenarios')]);
    const md = await mr.json(), sd = await sr.json();
  schema = {decider:{},inner_model:{},enumerator:{}};
  (md.outer||[]).forEach(m => { schema.decider[m.id]=m; allM[m.id]=m; });
  (md.inner||[]).forEach(m => { schema.inner_model[m.id]=m; allM[m.id]=m; });
  (md.enumerator||[]).forEach(m => schema.enumerator[m.id]=m);
  scens = (sd.scenarios||[]).sort((a,b)=>a.category.localeCompare(b.category)||a.name.localeCompare(b.name));
  cats = sd.categories||[];

  // Init custom tab
  switchTab('custom');
  setProfsC();
  renderCardPool();

  // Tab 1 — 完全信息：仅确定推演
  const ps = document.getElementById('pcat');
  ps.innerHTML = cats.filter(c=>c==='deduction').map(c=>`<option value="${c}">${CCN[c]||c}</option>`).join('');
  ps.value='deduction'; loadScP(); setProfsP();
  const firstP = scens.find(s=>s.category==='deduction') || scens[0];
  if (firstP) selP(firstP.id);

  // Tab 2 — 真实牌桌：目前题库只有 deduction 场景；类别下拉改为展示
  // 后端真实存在的类别（空壳类别曾让场景列表恒「无场景」、基准恒「无结果」）。
  const ts = document.getElementById('tcat');
  const tCats = cats.length ? cats : ['deduction'];
  ts.innerHTML = tCats.map(c=>`<option value="${c}">${CCN[c]||c}</option>`).join('');
  ts.value = tCats.includes('sampling') ? 'sampling' : tCats[0];
  T.cat = ts.value; loadScT(); setProfsT();
  const firstT = scens.find(s=>s.category===ts.value) || scens[0];
  if (firstT) selT(firstT.id);

  document.getElementById('persp-tabs').innerHTML = [0,1,2,3].map(i=>`<button class="ptab${i===0?' on':''}" onclick="swPersp(${i})">${PN[i]}</button>`).join('');
  } catch (e) {
    // A dead server used to leave the whole page silently uninitialized.
    const el = document.getElementById('arena-app') || document.body;
    el.insertAdjacentHTML('afterbegin',
      `<div style="background:#5c1a1a;color:#fff;padding:8px 14px;border-radius:6px;margin:8px">测试场初始化失败: ${e.message} — 请确认服务器正在运行后刷新页面</div>`);
  }
}

function switchTab(tab) {
  const tabMap = {custom:0, perfect:1, table:2};
  document.querySelectorAll('#arena-tabs .atab').forEach((b,i)=>b.classList.toggle('on',i===tabMap[tab]));
  document.querySelectorAll('.arena-row').forEach(el=>el.classList.toggle('on',el.id==='row-'+tab));
  document.getElementById('btn-dbg2').style.display = tab==='table'?'':'none';
}

// ==================================================================
// Scenario list helper
// ==================================================================
function renderScList(cid, cat, sid, fn) {
  const list = cat ? scens.filter(s=>s.category===cat) : scens;
  document.getElementById(cid).innerHTML = list.map(s=>
    `<div class="sc-item${sid===s.id?' sel':''}" onclick="${fn}('${s.id}')"><span class="sc">${CCN[s.category]||s.category}</span><span class="sn">${s.name}</span><span class="si">${s.hand_size}张${s.has_table?' · 桌面':''}</span></div>`).join('')||'<span class="emp">无场景</span>';
}

// ==================================================================
// Game-table renderer (reuses game.html zone layout)
//
// Two modes:
//   - sim (tab 确定推演): st is a simulator state; the center panel offers
//     manual play/pass + 分析 + 编辑.
//   - scenario (tab 真实牌桌): st is synthesized from the scenario detail;
//     the center panel offers 分析 only (manual steps never made sense here
//     and used to act on the OTHER tab's simulator).
// ==================================================================
function buildTable(containerId, st, opts) {
  const o = opts || {mode: 'sim'};
  // Selection set is per-tab: hardcoding P.selected highlighted cards from
  // the 确定推演 tab while viewing the 真实牌桌 tab (and vice versa).
  const selSet = o.selectedSet || P.selected;
  const el = document.getElementById(containerId);
  if (!el || !st) return;
  const pls = st.players||[];
  const names = ['你','右家','对家','左家'];
  const th = st.trick_history||[];
  const cp = st.current_player;
  const isMyTurn = cp === 0;

  // Build per-player latest action from trick_history
  const lastAction = {};
  for (const e of th) { lastAction[e.player] = e; }

  let html = '';
  for (let p = 0; p <= 3; p++) {
    const pos = p===0?'you':p===1?'right':p===2?'partner':'left';
    const pi = pls[p]||{};
    const cards = pi.hand||[];
    const thinking = cp===p ? ' thinking-zone' : '';

    html += `<div class="player-zone ${pos}${thinking}" id="az-${containerId}-${p}">`;
    html += `<div class="zone-header"><span class="name${p===0?' you':''}">${names[p]}</span><span class="hand-size">${pi.hand_size||cards.length}</span>张${pi.finished?' <span class="finished-tag" style="display:inline">已完成</span>':''}</div>`;
    if (cards.length) {
      html += `<div class="ahc" id="ahc-${containerId}-${p}">${scs(cards).map(c => {
        const sel = selSet.has(c.id) ? ' selected' : '';
        const clickable = (o.mode === 'sim' && cp===p) ? ' clickable' : '';
        const click = (o.mode === 'sim' && cp===p) ? ` data-cid="${c.id}" onclick="toggleArenaCard(${c.id})"` : '';
        return ac(c, sel+clickable, click);
      }).join('')}</div>`;
    }
    html += `</div>`;
  }

  // Play areas (状态区)
  const paPrefix = containerId === 'tbl-p' ? 'p' : 't';
  html += `<div class="cz-play-area you" id="${paPrefix}a-0"><span class="cz-pcards" id="${paPrefix}pcard-0"></span></div>`;
  html += `<div class="cz-play-area right" id="${paPrefix}a-1"><span class="cz-pcards" id="${paPrefix}pcard-1"></span></div>`;
  html += `<div class="cz-play-area partner" id="${paPrefix}a-2"><span class="cz-pcards" id="${paPrefix}pcard-2"></span></div>`;
  html += `<div class="cz-play-area left" id="${paPrefix}a-3"><span class="cz-pcards" id="${paPrefix}pcard-3"></span></div>`;

  // Center: mode-aware
  const infoBlock = `<div class="tinfo">级牌 <strong>Lv${st.level||2}</strong> · 回合${st.trick_number||1}</div>
    <div style="font-size:0.75em;color:#888">轮到: <b style="color:#daa520">${names[cp]}</b></div>
    ${st.can_pass ? '<div style="font-size:0.65em;color:#888">可过牌</div>' : ''}`;
  let centerActions;
  if (o.mode === 'scenario') {
    centerActions = `
    <div style="display:flex;gap:6px;justify-content:center;margin-top:4px">
      <button class="btn btn-g btn-sm" onclick="runT()">分析</button>
    </div>`;
  } else {
    centerActions = `
    <div style="display:flex;gap:6px;justify-content:center;margin-top:4px">
      <button class="btn btn-gn btn-sm" onclick="manualPlay()">出牌</button>
      ${st.can_pass ? '<button class="btn btn-gy btn-sm" onclick="manualPass()">过牌</button>' : ''}
    </div>
    <div style="display:flex;gap:6px;justify-content:center;margin-top:4px">
      <button class="btn btn-g btn-sm" onclick="runP()">分析</button>
      <button class="btn btn-gy btn-sm" onclick="customLoadFromSim(P.simState)">编辑</button>
    </div>`;
  }
  html += `<div class="tbl-ctr"><div style="background:rgba(0,0,0,0.3);border-radius:8px;padding:6px 8px;display:flex;flex-direction:column;align-items:center;gap:4px;font-size:0.78em">
    ${infoBlock}
    ${centerActions}
  </div></div>`;
  el.innerHTML = html;

  // Update play areas (状态区)
  for (let p = 0; p <= 3; p++) {
    renderPlayState(p, lastAction[p], cp, paPrefix + 'pcard-' + p);
  }
}

function toggleArenaCard(cid) {
  if (P.selected.has(cid)) P.selected.delete(cid); else P.selected.add(cid);
  // Scoped to the P-tab table: the C-tab runs its own live sim (with its
  // own toggleArenaCardC scope), and the global selector used to highlight
  // the same card id over there too.
  document.querySelectorAll(`#tbl-p .card[data-cid="${cid}"]`).forEach(el => {
    el.classList.toggle('selected', P.selected.has(cid));
  });
}

function _simNoSelectionHint(resId) {
  const el = document.getElementById(resId);
  if (el) el.innerHTML = '<span class="emp">先点击当前回合玩家的手牌选择要出的牌</span>' + el.innerHTML;
}

function manualPlay() {
  if (!P.simId) return;
  if (P.selected.size === 0) { _simNoSelectionHint('pres'); return; }
  stepP(Array.from(P.selected), false);
}

function manualPass() {
  if (!P.simId) return;
  stepP([], true);
}

// ==================================================================
// Tab 1 — Profiles
// ==================================================================
function setProfsP() {
  P.profs = [
    {id:'informed',label:'Informed'},
    {id:'round',label:'Round'},
    {id:'exact',label:'Exact',time_limit_ms:window.GUANDAN_PUBLIC_SERVICE?10000:20000},
    {id:'blind',label:'Blind'},
  ];
  renderProfsP();
}
function addProfP() { P.profs.push({id:'informed',label:'New'}); renderProfsP(); }
function rmProfP(i) { P.profs.splice(i,1); renderProfsP(); }
function upProfP(i,k,v) { P.profs[i][k]=v; if(k==='id' && v==='llm') for(const f of MODEL_INFO.llm.params) P.profs[i][f.key]=f.dflt; renderProfsP(); }

function _paramPreview(prof) {
  const info = MODEL_INFO[prof.id];
  if (!info) return '';
  const parts = [];
  for (const p of info.params) {
    const val = prof[p.key];
    if (val !== undefined && val !== p.dflt) {
      parts.push(`${p.label}=${LLMUI.escape(val)}`);
    }
  }
  // Include inner model params for MC/ISMCTS
  if (prof.id === 'mc' || prof.id === 'ismcts') {
    const innerId = prof.inner || 'informed';
    const innerInfo = MODEL_INFO[innerId];
    if (innerInfo) {
      for (const p of innerInfo.params) {
        const val = prof['inner.'+p.key];
        if (val !== undefined && val !== p.dflt) {
          parts.push(`内.${p.label}=${val}`);
        }
      }
    }
  }
  return parts.length ? parts.slice(0,5).join(', ') + (parts.length>5?'…':'') : '';
}

function renderProfsP() {
  const ids = ['informed','round','exact','blind','llm'];
  const opts = ids.map(id=>`<option value="${id}">${(MODEL_INFO[id]||{}).name||id}</option>`).join('');
  document.getElementById('profs-p').innerHTML = P.profs.map((p,i)=>{
    const sel = opts.replace(`value="${p.id}"`,`value="${p.id}" selected`);
    const preview = _paramPreview(p);
    return `<div class="prow"><div class="pn"><input type="text" value="${p.label||''}" onchange="upProfP(${i},'label',this.value)" placeholder="名称"><select onchange="upProfP(${i},'id',this.value);renderProfsP()">${sel}</select><button class="btn btn-gy btn-sm" style="padding:0 5px;font-size:0.7em" onclick="openModelPanel('P',${i},'${p.id}')" title="算法介绍与参数">ⓘ</button><button onclick="rmProfP(${i})">×</button></div>${preview?`<div class="param-preview">${preview}</div>`:''}</div>`;
  }).join('')+`<button class="btn btn-gy btn-sm" style="margin-top:2px" onclick="addProfP()">+ 模型</button>`;
}

// ==================================================================
// Tab 1 — Select scenario
// ==================================================================
// Tab 1 — Scenario select → init simulator
// ==================================================================
async function loadScP() { P.cat=document.getElementById('pcat').value; renderScList('sc-list',P.cat,P.sid,'selP'); }
async function selP(id) {
  P.sid=id; P.res=[]; P.selected.clear(); loadScP();
  // Kill any in-flight analysis and invalidate stale responses: results
  // from the previous scenario used to render under the new one.
  if (P.running) stopP();
  P.reqSeq = (P.reqSeq||0) + 1;
  const seq = P.reqSeq;
  const pres = document.getElementById('pres');
  pres.innerHTML='<span class="emp">初始化模拟...</span>'; document.getElementById('prcnt').textContent='';
  try {
    const r = await fetch('/api/arena/sim/init',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scenario_id:id})});
    const j = await r.json();
    if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
    if (seq !== P.reqSeq) return;   // superseded by a newer selection
    P.simState = j;
    P.simId = j.sim_id;
    P.res=[];
    pres.innerHTML='<span class="emp">点击分析</span>';
    buildTable('tbl-p', P.simState);
    // Scenario info: best-effort AFTER the sim is live. No seq re-check here
    // would let a slow fetch for the OLD scenario overwrite dbg-sc-p, and an
    // await-throw used to roll back the (already successful) sim init.
    (async () => {
      try {
        const sr = await fetch('/api/arena/scenarios/'+id);
        if (!sr.ok) return;
        const s = await sr.json();
        if (seq !== P.reqSeq) return;   // user switched scenarios meanwhile
        document.getElementById('dbg-sc-p').innerHTML=`<div><b>${s.name}</b> <span style="color:#888">${s.category}</span></div><div style="color:#aaa;white-space:pre-wrap">${s.description||''}</div>`+(s.reasoning?`<div style="color:#daa520;margin-top:2px">预期: ${s.reasoning}</div>`:'');
      } catch (e) { /* detail panel is best-effort */ }
    })();
  } catch (e) {
    if (seq !== P.reqSeq) return;
    P.simState = null; P.simId = null;
    pres.innerHTML = `<span style="color:#e74c3c;font-size:0.82em">初始化失败: ${e.message}</span>`;
  }
}

// ==================================================================
// Tab 1 — Step (execute chosen play/pass)
// ==================================================================
async function stepP(cardIds, pass) {
  if (!P.simId) return;
  if (P.stepping) return;   // in-flight guard: double-click used to apply two steps
  const hadRunning = !!(P.running && P.abort);
  if (hadRunning) stopP();
  P.stepping = true;
  P._suppressRender = true;
  P.res = [];
  const presEl = document.getElementById('pres');
  presEl.innerHTML = hadRunning ? '<div style="color:#e67e22;font-size:0.78em;padding:4px;margin-bottom:4px;background:rgba(230,126,34,0.08);border-radius:4px">已放弃等待中的分析</div>' : '<span class="emp">已执行，点击分析继续</span>';
  document.getElementById('prcnt').textContent = '';

  try {
    const body = {sim_id:P.simId, pass:!!pass};
    if (!pass) body.card_ids = cardIds;
    const r = await fetch('/api/arena/sim/step',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const newState = await r.json().catch(() => ({}));
    if (r.status === 404 || newState.error === 'Simulator not found') {
      // The sim expired or was evicted — clear the dead handle so the UI
      // stops firing every later action at a ghost (P-tab previously kept
      // the stale sim_id and all later 执行/分析 hit nothing).
      P.simId = null; P.simState = null;
      presEl.innerHTML = `<span style="color:#e74c3c;font-size:0.82em">模拟器已过期，请重新选择场景初始化</span>`;
      return;
    }
    if (newState.error) {
      presEl.innerHTML = `<span style="color:#e74c3c;font-size:0.82em">${newState.error}</span>` + presEl.innerHTML;
      return;
    }
    P.simState = newState;
    P.selected.clear();
    buildTable('tbl-p', P.simState);
  } catch (e) {
    presEl.innerHTML = `<span style="color:#e74c3c;font-size:0.82em">请求失败: ${e.message}</span>` + presEl.innerHTML;
  } finally {
    P.stepping = false;
    P._suppressRender = false;
  }
}

// ==================================================================
// Tab 1 — Analysis (non-blocking, with stop)
// ==================================================================
async function runP() {
  if (!P.simId) return;
  if (P.running) { stopP(); return; }
  P.running=true; P.res=[]; P.abort=new AbortController();
  P.runSeq = (P.runSeq||0) + 1;
  const seq = P.runSeq;
  document.getElementById('pres').innerHTML=''; const btn=document.getElementById('btn-ap');
  btn.textContent='停止'; btn.className='btn btn-red btn-sm';
  // Pass all profile params through to API
  const models = P.profs.map(p=>{const m={id:p.id,label:p.label};for(const k of Object.keys(p)){if(k!=='id'&&k!=='label')m[k]=p[k];}return m;});
  document.getElementById('prcnt').textContent=`(0/${models.length})`;
  for (const m of models) {   // serial: analyze clears a global log buffer per request, parallel calls clobbered each other's debug logs
    try {
      const r = await fetch('/api/arena/sim/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sim_id:P.simId,models:[m]}),signal:P.abort.signal});
      if (seq !== P.runSeq) return;    // scene changed mid-run
      if (!r.ok) P.res.push({model_id:m.id,model_name:m.label||m.id,error:'HTTP '+r.status});
      else { const d=await r.json(); if(d.results)P.res.push(...d.results); }
    } catch(e) {
      if (e.name==='AbortError') break;
      if (seq !== P.runSeq) return;
      P.res.push({model_id:m.id,model_name:m.label||m.id,error:e.message});
    }
    if (seq !== P.runSeq) return;
    renderResP(); document.getElementById('prcnt').textContent=`(${P.res.length}/${models.length})`;
  }
  if (seq !== P.runSeq) return;
  finishP();
}
function stopP() { if(P.abort){P.abort.abort();P.abort=null;} finishP(); }
function finishP() { P.running=false; const btn=document.getElementById('btn-ap'); btn.textContent='分析'; btn.className='btn btn-gn btn-sm'; }
function _renderDetail(detail, modelId) {
  if (!detail) return '';
  let h = '';
  // Decomposed score terms (unified scorer). The backend defines the score as
  // the SUM of these terms, so this breakdown cannot drift from the number it
  // explains — it is the actual computation, not a post-hoc narration.
  if (detail.terms && typeof detail.terms === 'object') {
    const LBL = {tempo:'轮次', usage:'用量', bomb:'炸弹', team:'团队', control:'控制'};
    const parts = Object.keys(detail.terms).map(k=>{
      const v = detail.terms[k];
      const col = v > 0 ? '#27ae60' : (v < 0 ? '#e74c3c' : '#888');
      return `${LBL[k]||k}:<b style="color:${col}">${v>0?'+':''}${v}</b>`;
    });
    const tot = detail.total_score!==undefined ? detail.total_score : '?';
    h += `<div style="font-size:0.92em;color:#bbb;margin-top:3px;line-height:1.5">分解 ${parts.join(' &nbsp;')} &nbsp;→ 合计:<b style="color:#27ae60">${tot}</b>`
       + (detail.value_kind==='heuristic_score' ? ` <span style="color:#777">(启发式评分，非概率)</span>` : '')
       + `</div>`;
  }
  // Score breakdown (Informed/Round/Blind)
  if (detail.round_score !== undefined || detail.total_score !== undefined) {
    h += '<div style="font-size:0.95em;color:#ddd;margin-top:4px;margin-bottom:2px;border-top:1px solid rgba(255,255,255,0.08);padding-top:4px;line-height:1.5">';
    if (detail.rounds_before !== undefined) h += `轮次:${detail.rounds_before}→${detail.rounds_after}  `;
    if (detail.round_score !== undefined) h += `轮次分:<b style="color:#f1c40f">${detail.round_score}</b>  `;
    if (detail.gap_score !== undefined) h += `差距分:<b style="color:#f1c40f">${detail.gap_score}</b>  `;
    if (detail.counter_label) h += `控权:<b style="color:${detail.counter_score>0?'#27ae60':'#e74c3c'}">${detail.counter_label}(${detail.counter_score})</b>  `;
    if (detail.bomb_label) h += `炸弹:<b style="color:#e67e22">${detail.bomb_label}(${detail.bomb_penalty})</b>  `;
    if (detail.total_score !== undefined) h += `→ 总分:<b style="color:#27ae60;font-size:1.05em">${detail.total_score}</b>`;
    h += '</div>';
  }
  // Team/opp round info (RoundScorer specific)
  if (detail.team_before !== undefined) {
    h += `<div style="font-size:0.92em;color:#bbb;line-height:1.5">队轮:<b style="color:#f1c40f">${detail.team_before}→${detail.team_after}</b>  敌轮:${detail.opp_before}→${detail.opp_after}  差距:<b style="color:${detail.gap_after>0?'#e74c3c':'#27ae60'}">${detail.gap_before}→${detail.gap_after}</b></div>`;
  }
  // Exact solver stats
  if (detail.nodes_searched !== undefined) {
    h += `<div style="font-size:0.95em;color:#ddd;margin-top:4px;border-top:1px solid rgba(255,255,255,0.08);padding-top:4px;line-height:1.5">搜索:<b style="color:#f1c40f">${detail.nodes_searched}</b>节点  深度:<b style="color:#f1c40f">${detail.max_depth_reached}</b>  终局:<b style="color:#f1c40f">${detail.terminal_evals}</b>${detail.timed_out?'  ⚠超时':''}  精确值:<b style="color:#27ae60;font-size:1.05em">${detail.exact_value!==undefined?detail.exact_value:'?'}</b></div>`;
  }
  // MC sample stats
  if (detail.samples !== undefined && detail.wins !== undefined) {
    const wr = detail.samples>0?Math.round(detail.wins/detail.samples*100):0;
    h += `<div style="font-size:0.95em;color:#ddd;line-height:1.5">采样:<b style="color:#27ae60">${detail.wins}/${detail.samples}</b> (胜率<b style="color:#f1c40f">${wr}%</b>)  引擎:${detail.sim_agent||'?'}</div>`;
  }
  // ISMCTS visit stats
  if (detail.visits !== undefined) {
    const wr = detail.visits>0?Math.round(detail.wins/detail.visits*100):0;
    h += `<div style="font-size:0.95em;color:#ddd;line-height:1.5">访问:<b style="color:#27ae60">${detail.wins}/${detail.visits}</b> (胜率<b style="color:#f1c40f">${wr}%</b>)  UCB C=${detail.ucb_c}</div>`;
  }
  return h;
}

function renderResP() {
  if (P._suppressRender) return;
  const el=document.getElementById('pres'); if(!P.res.length){el.innerHTML='<span class="emp">无结果</span>';return;}
  // Remember which model detail sections are open
  const openModels = new Set();
  el.querySelectorAll('.mres .mcand[open]').forEach(d => {
    const mn = d.closest('.mres')?.querySelector('.mn')?.textContent;
    if (mn) openModels.add(mn);
  });
  el.innerHTML = P.res.map(r=>{
    if(r.error) return `<div class="mres"><div class="mn">${r.model_name||r.model_id}</div><div class="me">${r.error}</div></div>`;
    const m=r.metrics||{},ch=r.choice;
    const isPass = r.pass_chosen;
    const chCards = ch?ch.card_ids||[]:[];
    let chH = isPass?'<span style="color:#e67e22;font-weight:bold">过牌</span>':(ch?`<span class="combo-tag" style="background:#daa520;color:#222;padding:1px 4px;border-radius:3px;font-size:0.7em">${ch.combo_type||'?'}</span> ${(ch.cards||[]).join(' ')}`:'?');
    let stepBtn = `<button class="btn btn-gn btn-sm" onclick="stepP(${JSON.stringify(chCards)},${isPass})" style="margin-left:6px">执行</button>`;
    const cds=r.candidates||[];
    const mn = r.model_name||r.model_id;
    const openAttr = openModels.has(mn) ? ' open' : '';
    let cdHtml = cds.length?`<details class="mcand"${openAttr}><summary>候选 (${cds.length})</summary>`+cds.map((c,i)=>{const best=i===0;const cad=c.card_ids||[];const isCp=c.combo_type==='PASS';
      const detHtml = _renderDetail(c.detail, r.model_id);
      return `<div class="crow${best?' best':''}"><div class="cr-main">${isCp?'<span style="color:#e67e22;font-weight:bold">过牌</span>':`<span class="combo-tag" style="background:#daa520;color:#222;padding:1px 2px;border-radius:2px;font-size:0.62em">${c.combo_type||'?'}</span> ${(c.cards||[]).join(' ')}`}<span style="color:#aaa;font-size:0.78em;margin-left:auto">${c.score!=null?c.score.toFixed(1):''}${c.win_rate!=null?' | '+(c.win_rate*100).toFixed(1)+'%':''}</span><button class="btn btn-gn btn-sm" onclick="stepP(${JSON.stringify(cad)},${isCp})" style="margin-left:4px;font-size:0.65em;padding:1px 5px">执行</button></div>${detHtml?`<div class="cr-detail">${detHtml}</div>`:''}</div>`}).join('')+'</details>':'';
    return `<div class="mres"><div class="mh"><span class="mn">${mn}</span><span class="mt">${m.elapsed_ms!=null?m.elapsed_ms.toFixed(0)+'ms':''}${m.timed_out?' ⚠':''}</span></div><div class="mc">${chH} ${ch&&ch.score!=null?`<span class="mw">${ch.score.toFixed(1)}</span>`:''} ${ch&&ch.win_rate!=null?`<span class="mw">${(ch.win_rate*100).toFixed(1)}%</span>`:''} ${stepBtn}</div>${LLMUI.metrics(m)}${cdHtml}</div>`;
  }).join('');
}

// ==================================================================
// Tab 2 — Profiles
// ==================================================================
function setProfsT() {
  T.profs = [
    {id:'mc',label:'MC+Informed+Full',num_samples:100,time_limit_ms:8000,inner:'informed',enumerator:'full',sampler:'random'},
    {id:'blind',label:'Blind默认'},
  ];
  renderProfsT();
}
function addProfT() { T.profs.push({id:'mc',label:'New',num_samples:100,time_limit_ms:8000,inner:'informed',enumerator:'full',sampler:'random'}); renderProfsT(); }
function rmProfT(i) { T.profs.splice(i,1); renderProfsT(); }
function upProfT(i,k,v) { T.profs[i][k]=v; if(k==='id' && v==='llm') for(const f of MODEL_INFO.llm.params) T.profs[i][f.key]=f.dflt; renderProfsT(); }

function renderProfsT() {
  const dOpts = ['mc','ismcts','blind','llm'].map(id=>`<option value="${id}">${(MODEL_INFO[id]||{}).name||id}</option>`).join('');
  document.getElementById('profs-t').innerHTML = T.profs.map((p,i)=>{
    const sel = dOpts.replace(`value="${p.id}"`,`value="${p.id}" selected`);
    const isMC = p.id==='mc'||p.id==='ismcts';
    const preview = _paramPreview(p);
    let xtra = '';
    if (isMC) {
      const innerName = (MODEL_INFO[p.inner||'informed']||{}).name||p.inner||'Informed';
      const enumName = {full:'全面枚举',top_n:'预筛TopN',memory:'记忆感知'}[p.enumerator]||p.enumerator||'full';
      xtra = `<span style="font-size:0.68em;color:#666;margin-left:2px">N=${p.num_samples||128}ms=${p.time_limit_ms||10000}内=${innerName}枚=${enumName}</span>`;
    }
    return `<div class="prow"><div class="pn"><input type="text" value="${p.label||''}" onchange="upProfT(${i},'label',this.value)" placeholder="名称"><select onchange="upProfT(${i},'id',this.value);renderProfsT()">${sel}</select><button class="btn btn-gy btn-sm" style="padding:0 5px;font-size:0.7em" onclick="openModelPanel('T',${i},'${p.id}')" title="算法介绍与参数">ⓘ</button><button onclick="rmProfT(${i})">×</button>${xtra}</div>${preview?`<div class="param-preview">${preview}</div>`:''}</div>`;
  }).join('')+`<button class="btn btn-gy btn-sm" style="margin-top:2px" onclick="addProfT()">+ 模型</button>`;
}
function collectProfsT() {
  return T.profs.map(p=>{const e={};for(const k of Object.keys(p)){if(k!=='label')e[k]=p[k];}e.label=p.label;return e;});
}

// ==================================================================
// Tab 2 — Select scenario + render table
// ==================================================================
function loadScT() { T.cat=document.getElementById('tcat').value; renderScList('sc-list2',T.cat,T.sid,'selT'); }
async function selT(id) {
  T.sid=id; loadScT();
  // Invalidate stale responses + abort in-flight analysis on scene change.
  if (T.running) stopT();
  T.reqSeq = (T.reqSeq||0) + 1;
  const seq = T.reqSeq;
  try {
    const [r1,r2] = await Promise.all([fetch('/api/arena/scenarios/'+id),fetch('/api/arena/scenarios/'+id+'/perspectives')]);
    const d1 = await r1.json(); const d2 = await r2.json();
    if (!r1.ok || d1.error) throw new Error(d1.error || ('HTTP ' + r1.status));
    if (seq !== T.reqSeq) return;
    T.detail=d1; T.persps=d2.perspectives||{};
    T.res=[]; document.getElementById('tres').innerHTML='<span class="emp">点击分析</span>'; document.getElementById('trcnt').textContent='';
    renderTableT(); updPerspInfo();
    const s=T.detail;
    document.getElementById('dbg-sc').innerHTML=`<div><b>${s.name}</b> <span style="color:#888">${s.category}</span></div><div style="color:#aaa;white-space:pre-wrap">${s.description||''}</div>`+(s.reasoning?`<div style="color:#daa520;margin-top:2px">预期: ${s.reasoning}</div>`:'');
    document.getElementById('dbg-ai').innerHTML=''; document.getElementById('dbg-uk').innerHTML='';
  } catch (e) {
    if (seq !== T.reqSeq) return;
    T.detail = null;
    document.getElementById('tres').innerHTML = `<span style="color:#e74c3c;font-size:0.82em">场景加载失败: ${e.message}</span>`;
  }
}

function scenarioTableState(detail) {
  // Synthesize a buildTable-shaped state from a scenario detail (the
  // analyzer's perspective is always seat 0; the table combo, if any, is
  // shown as the latest trick action of table_player).
  const players = [
    {hand: detail.hand || [], hand_size: (detail.hand || []).length, finished: false},
    {hand: (detail.opponents||{})['1'] || [], hand_size: ((detail.opponents||{})['1'] || []).length, finished: false},
    {hand: (detail.opponents||{})['2'] || [], hand_size: ((detail.opponents||{})['2'] || []).length, finished: false},
    {hand: (detail.opponents||{})['3'] || [], hand_size: ((detail.opponents||{})['3'] || []).length, finished: false},
  ];
  const trick_history = [];
  const tp = detail.table_player;
  if (detail.table && detail.table.length && tp != null && tp >= 0) {
    trick_history.push({player: tp, pass: false,
      combo: {type: 'TABLE', type_cn: '桌面', cards: detail.table,
              card_ids: detail.table.map(c => c.id), length: detail.table.length}});
  }
  return {
    players, current_player: 0, trick_history,
    can_pass: false, level: detail.level || 2, trick_number: 1,
  };
}

function renderTableT() {
  if (!T.detail) return;
  // The 真实牌桌 table is read-only — it must not inherit the 确定推演
  // tab's card selection highlight.
  buildTable('tbl-t', scenarioTableState(T.detail), {mode: 'scenario', selectedSet: new Set()});
  // Unknown cards
  if (T.debug||T.persp>0) {
    const s=T.detail; if(!s) return;
    const seen=new Set();(s.hand||[]).forEach(c=>seen.add(c.id));
    const opp=s.opponents||{}; for(let p=1;p<=3;p++) (opp[String(p)]||[]).forEach(c=>seen.add(c.id));
    (s.played_cards||[]).forEach(c=>seen.add(c.id));(s.table||[]).forEach(c=>seen.add(c.id));
    const uk=[]; for(let i=0;i<108;i++) if(!seen.has(i)) uk.push(i);
    document.getElementById('dbg-uk').innerHTML=`<div style="color:#888">未知牌: ${uk.length}张 (总额108)</div><div style="font-size:0.7em;color:#666;margin-top:1px">ID: ${uk.slice(0,20).join(',')}${uk.length>20?'...':''}</div>`;
  }
}

// ==================================================================
// Tab 2 — Perspective, Debug, Analysis
// ==================================================================
function swPersp(pid) { T.persp=pid; document.querySelectorAll('#persp-tabs .ptab').forEach((b,i)=>b.classList.toggle('on',i===pid)); updPerspInfo(); renderTableT(); }
function updPerspInfo() { const pv=T.persps[String(T.persp)]; if(pv) document.getElementById('persp-info').textContent=`${pv.player_name||PN[T.persp]} · 手牌${pv.my_hand_size||0}张 · ${pv.table||'桌面空'}`; }
function toggleDebugT() { T.debug=!T.debug; const b=document.getElementById('btn-dbg2'); b.style.background=T.debug?'#27ae60':'#555'; b.style.color='#fff'; renderTableT(); }

async function runT() {
  if (!T.sid) return;
  if (T.running) { stopT(); return; }
  T.running=true; T.res=[]; T.abort=new AbortController();
  T.runSeq = (T.runSeq||0) + 1;
  const seq = T.runSeq;
  document.getElementById('tres').innerHTML=''; const btn=document.getElementById('btn-at');
  btn.textContent='停止'; btn.className='btn btn-red btn-sm';
  const models = collectProfsT();
  document.getElementById('trcnt').textContent=`(0/${models.length})`;
  for (const m of models) {   // serial: per-request game_logger.clear() clobbered parallel debug logs
    try {
      const r = await fetch('/api/arena/analyze/scenario',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scenario_id:T.sid,models:[m],perspective:T.persp,debug:T.debug}),signal:T.abort.signal});
      if (seq !== T.runSeq) return;
      if (!r.ok) T.res.push({model_id:m.id,model_name:m.label||m.id,error:'HTTP '+r.status});
      else { const d=await r.json(); if(d.results)T.res.push(...d.results); if(T.debug) renderDbgT(d.results); }
    } catch(e) {
      if (e.name==='AbortError') break;
      if (seq !== T.runSeq) return;
      T.res.push({model_id:m.id,model_name:m.label||m.id,error:e.message});
    }
    if (seq !== T.runSeq) return;
    renderResT(); document.getElementById('trcnt').textContent=`(${T.res.length}/${models.length})`;
  }
  if (seq !== T.runSeq) return;
  finishT();
}
function stopT() { if(T.abort){T.abort.abort();T.abort=null;} finishT(); }
function finishT() { T.running=false; const btn=document.getElementById('btn-at'); btn.textContent='分析'; btn.className='btn btn-gn btn-sm'; }

// ==================================================================
// Tab 2 — 教学解读（陪练视角）: 多模型同局面对比
// ==================================================================

/** Wilson 95% interval for k successes in n trials (pure math, no deps). */
function wilsonCI(k, n, z=1.96) {
  if (!n || n <= 0) return null;
  const p = k / n, z2 = z * z;
  const den = 1 + z2 / n;
  const center = (p + z2 / (2 * n)) / den;
  const half = (z * Math.sqrt(p * (1 - p) / n + z2 / (4 * n * n))) / den;
  return [Math.max(0, center - half), Math.min(1, center + half)];
}

/** Per-candidate sampling stats: mc/ismcts carry detail.{samples,visits,wins}. */
function _candStats(c) {
  const d = c.detail || {};
  const n = d.samples != null ? d.samples : (d.visits != null ? d.visits : null);
  const k = d.wins != null ? d.wins : null;
  if (n == null || k == null || n <= 0) return { n: null, k: null, ci: null };
  return { n, k, ci: wilsonCI(k, n) };
}

function _playKey(c) {
  if (!c) return 'none';
  if (c.combo_type === 'PASS') return 'PASS';
  return (c.card_ids || []).slice().sort((a, b) => a - b).join(',');
}

function _playLabel(c) {
  if (!c) return '?';
  if (c.combo_type === 'PASS') return '过牌';
  return `${c.combo_type || '?'} ${(c.cards || []).join(' ')}`;
}

function _pct(x) { return (x * 100).toFixed(1) + '%'; }

/**
 * 教学解读：在多个模型跑完同一局面后，给出
 *   1) 一致/分歧结论（含模型各自的选择与不确定性）
 *   2) 采样噪声区间（Wilson）与"领先是否在噪声内"的判断
 *   3) 教学要点（本次分歧暴露了各模型的偏好差异）
 * 数据全部来自己有的 analyze 结果，不新增后端接口。
 */
function teachT() {
  const el = document.getElementById('teach');
  if (!el) return;
  const ok = (T.res || []).filter(r => !r.error && r.choice);
  if (ok.length < 1) { el.innerHTML = '<span class="emp">跑一次分析后生成解读</span>'; return; }

  const rows = ok.map(r => {
    const c = r.choice;
    const st = _candStats(c);
    const cands = (r.candidates || []).filter(x => x.combo_type !== 'PASS' || true);
    // runner-up = the next candidate that is a different play
    const others = cands.filter(x => _playKey(x) !== _playKey(c));
    const runner = others.length ? others[0] : null;
    const rSt = runner ? _candStats(runner) : null;
    return { r, name: r.model_name || r.model_id, choice: c, key: _playKey(c), st, runner, rSt };
  });

  const groups = new Map();
  for (const row of rows) {
    if (!groups.has(row.key)) groups.set(row.key, []);
    groups.get(row.key).push(row);
  }

  let html = '';
  // --- 结论 ---
  if (groups.size === 1) {
    const first = rows[0];
    html += `<div class="teach-head ok">模型一致：<b>${_playLabel(first.choice)}</b></div>`;
  } else {
    html += `<div class="teach-head diff">模型分歧（${groups.size} 种选择）</div>`;
    let i = 0;
    for (const [key, group] of groups) {
      i++;
      const lead = group[0];
      const wr = lead.choice.win_rate != null ? ` 胜率 ${_pct(lead.choice.win_rate)}`
        : (lead.choice.score != null ? ` 评分 ${lead.choice.score.toFixed(1)}` : '');
      const ci = lead.st && lead.st.ci ? ` (95% CI ${_pct(lead.st.ci[0])}–${_pct(lead.st.ci[1])})` : '';
      const who = group.map(g => g.name).join('、');
      html += `<div class="teach-row"><span class="teach-tag">${i}</span>` +
        `<b>${_playLabel(lead.choice)}</b><span class="teach-meta">${who}${wr}${ci}</span></div>`;
    }
  }

  // --- 每个模型的细节：领先幅度 + 采样量 ---
  html += '<div class="teach-sec">各模型依据</div>';
  for (const row of rows) {
    const st = row.st;
    const bits = [];
    if (row.choice.win_rate != null) bits.push(`胜率 ${_pct(row.choice.win_rate)}`);
    if (st.n) bits.push(`样本 ${st.n}`);
    if (row.choice.score != null) bits.push(`评分 ${row.choice.score.toFixed(1)}`);
    let gap = '';
    if (row.runner && row.choice.win_rate != null && row.runner.win_rate != null) {
      const d = (row.choice.win_rate - row.runner.win_rate) * 100;
      const overlap = st.ci && row.rSt && row.rSt.ci &&
        st.ci[0] <= row.rSt.ci[1] && row.rSt.ci[0] <= st.ci[1];
      gap = `；领先次优 ${d.toFixed(1)}pp${overlap ? '（区间重叠 → 差异可能在采样噪声内）' : '（区间不重叠 → 优势较稳健）'}`;
    }
    const reason = row.choice.reasoning ? `<div class="teach-reason">${row.choice.reasoning}</div>` : '';
    html += `<div class="teach-row"><span class="teach-model">${row.name}</span>` +
      `<span class="teach-meta">${bits.join(' · ')}${gap}</span>${reason}</div>`;
  }

  // --- 教学要点 ---
  const tips = [];
  const noSamples = rows.filter(x => !x.st.n);
  const lowSamples = rows.filter(x => x.st.n && x.st.n < 30);
  if (groups.size > 1) {
    tips.push('分歧本身就是信息：不同评估函数在同一局面给出不同答案，说明该局面接近"势均力敌"，' +
      '人类牌手在此类局面上也常出现分歧。');
  } else {
    tips.push('多个独立模型给出同一选择，说明该局面存在明确的稳健解，可作为标准打法记忆。');
  }
  if (noSamples.length) {
    tips.push(`有 ${noSamples.length} 个模型是启发式打分（无采样）：它的分数是"偏好强度"，` +
      '没有概率含义，不能与蒙特卡洛胜率直接比较。');
  }
  if (lowSamples.length) {
    tips.push(`有模型样本数 < 30（${lowSamples.map(x => x.name + ':' + x.st.n).join('、')}）：` +
      '胜率估计噪声较大，结论仅作参考。');
  }
  if (rows.some(x => x.st.ci)) {
    tips.push('注意：这里的 95% 区间只反映**采样噪声**（同样的对手假设下重复抽样的波动），' +
      '不包含"对手真实手牌未知"带来的不确定性——真实对局的不确定性更大。');
  }
  html += '<div class="teach-sec">教学要点</div><ul class="teach-tips">' +
    tips.map(t => `<li>${t}</li>`).join('') + '</ul>';

  el.innerHTML = html;
}

function renderResT() {
  const el=document.getElementById('tres'); if(!T.res.length){el.innerHTML='<span class="emp">无结果</span>';teachT();return;}
  // Remember which model detail sections are open
  const openModels = new Set();
  el.querySelectorAll('.mres .mcand[open]').forEach(d => {
    const mn = d.closest('.mres')?.querySelector('.mn')?.textContent;
    if (mn) openModels.add(mn);
  });
  el.innerHTML = T.res.map(r=>{
    if(r.error) return `<div class="mres"><div class="mn">${r.model_name||r.model_id}</div><div class="me">${r.error}</div></div>`;
    const m=r.metrics||{},ch=r.choice; const wr=ch&&ch.win_rate!=null?(ch.win_rate*100).toFixed(1)+'%':'';
    let chH = r.pass_chosen?'<span style="color:#e67e22;font-weight:bold">过牌</span>':(ch?`<span class="combo-tag" style="background:#daa520;color:#222;padding:1px 4px;border-radius:3px;font-size:0.7em">${ch.combo_type||'?'}</span> ${(ch.cards||[]).join(' ')}`:'?');
    const cds=r.candidates||[];
    const mn = r.model_name||r.model_id;
    const openAttr = openModels.has(mn) ? ' open' : '';
    let cdHtml = cds.length?`<details class="mcand"${openAttr}><summary>候选 (${cds.length})</summary>`+cds.map((c,i)=>{const best=i===0;const cwr=c.win_rate!=null?Math.round(c.win_rate*100):0;const detHtml=_renderDetail(c.detail,r.model_id);return `<div class="crow${best?' best':''}"><div class="cr-main">${c.combo_type==='PASS'?'<span style="color:#e67e22;font-weight:bold">过牌</span>':`<span class="combo-tag" style="background:#daa520;color:#222;padding:1px 2px;border-radius:2px;font-size:0.62em">${c.combo_type||'?'}</span> ${(c.cards||[]).join(' ')}`}<span class="cwr">${cwr?`<span class="wbar" style="width:${Math.max(cwr,1)}px"></span><span class="wtxt">${cwr}%</span>`:''}</span></div>${detHtml?`<div class="cr-detail">${detHtml}</div>`:''}</div>`}).join('')+'</details>':'';
    return `<div class="mres"><div class="mh"><span class="mn">${mn}</span><span class="mt">${m.elapsed_ms!=null?m.elapsed_ms.toFixed(0)+'ms':''}${m.timed_out?' ⚠':''}</span></div><div class="mc">${chH} ${wr?`<span class="mw">${wr}</span>`:''}</div>${LLMUI.metrics(m)}${cdHtml}</div>`;
  }).join('');
  teachT();
}

function renderDbgT(results) {
  const wd = results.find(r=>r.debug&&r.debug.ai_log);
  if (wd) {
    const entries = wd.debug.ai_log||[]; let html='';
    for (const e of entries) {
      const pn=PN[e.player]||('P'+e.player);
      if (e.type==='decision_start') html+=`<div style="margin-bottom:2px"><b style="color:#daa520">${pn}</b> ${e.data.agent||'?'} · ${e.data.hand_size||'?'}张</div>`;
      else if (e.type==='decision_end') html+=`<div style="font-size:0.76em;color:#aaa;margin-bottom:2px">选:<b style="color:#27ae60">${e.data.choice||'?'}</b>${e.data.choice_win_rate!=null?` · <b style="color:#f1c40f">${(e.data.choice_win_rate*100).toFixed(1)}%</b>`:''} · ${e.data.elapsed_ms||0}ms${e.data.timed_out?' ⚠':''}</div>`;
    }
    document.getElementById('dbg-ai').innerHTML = html||'<span style="color:#666">无日志</span>';
  }
}

// ==================================================================
// Tab 2 — Benchmark
// ==================================================================
async function benchT() {
  const cat=document.getElementById('tcat').value||''; const models=collectProfsT();
  document.getElementById('bsect').style.display='block'; document.getElementById('bsum').innerHTML='<span style="color:#888;font-size:0.76em">运行中...</span>';
  const btn=document.getElementById('btn-bt');
  btn.textContent='...'; btn.disabled=true;
  try {
    const r=await fetch('/api/arena/benchmark',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({category:cat,models})});
    const d=await r.json().catch(()=>({}));
    if (!r.ok || d.error) throw new Error(d.error || ('HTTP ' + r.status));
    const sum=d.summary||[];
    document.getElementById('bsum').innerHTML=sum.length?`<h4 style="font-size:0.76em;color:#daa520;margin:3px 0">排行榜</h4><table style="width:100%;font-size:0.74em;border-collapse:collapse"><tr style="color:#888"><th>模型</th><th>准确率</th><th>正确/总数</th><th>平均</th></tr>${sum.map(s=>`<tr style="border-bottom:1px solid rgba(255,255,255,0.02)"><td>${s.model_name}</td><td style="color:${s.accuracy>=80?'#27ae60':'#e67e22'}">${s.accuracy}%</td><td style="color:#aaa">${s.correct}/${s.total}</td><td style="color:#888">${s.avg_ms}ms</td></tr>`).join('')}</table>`:'<span style="color:#888">无结果</span>';
    const det=d.results||[];
    document.getElementById('bdet').innerHTML=det.length?`<h4 style="font-size:0.76em;color:#daa520;margin:3px 0">详情</h4><table style="width:100%;font-size:0.68em;border-collapse:collapse"><tr style="color:#888"><th>场景</th><th>模型</th><th>选择</th></tr>${det.map(r=>`<tr style="border-bottom:1px solid rgba(255,255,255,0.02)"><td style="color:#aaa">${r.scenario_name||''}</td><td>${r.model_name||''}</td><td style="color:${r.correct?'#27ae60':'#e74c3c'}">${r.choice_type||'?'} ${(r.chosen_cards||[]).join(' ')}${r.pass_chosen?'过':''} ${r.correct?'✓':'✗'}</td></tr>`).join('')}</table>`:'';
  } catch (e) {
    document.getElementById('bsum').innerHTML=`<span style="color:#e74c3c;font-size:0.76em">基准失败: ${e.message}</span>`;
  } finally {
    // try/finally: a single 500 used to leave the button disabled forever
    btn.textContent='基准'; btn.disabled=false;
  }
}
// ==================================================================
// Custom scenario state
// ==================================================================
let C = {
  hands: {0:[], 1:[], 2:[], 3:[]},
  zone_play: {0:{action:'turn',cards:[]}, 1:{action:'pass',cards:[]}, 2:{action:'pass',cards:[]}, 3:{action:'pass',cards:[]}},
  level: 2,
  focus_player: 0,
  focus_play: null,
  simId: null,
  simState: null,
  profs: [],
  res: [],
  selected: new Set(),
  running: false,
  abort: null,
  _suppressRender: false,
  sim_mode: false,
  _history: [],
  _maxHistory: 50,
};

// Undo helpers
function pushUndoState() {
  if (C.sim_mode) return;
  C._history.push({
    hands: {0:[...C.hands[0]], 1:[...C.hands[1]], 2:[...C.hands[2]], 3:[...C.hands[3]]},
    zone_play: {
      0:{action:C.zone_play[0].action, cards:[...C.zone_play[0].cards]},
      1:{action:C.zone_play[1].action, cards:[...C.zone_play[1].cards]},
      2:{action:C.zone_play[2].action, cards:[...C.zone_play[2].cards]},
      3:{action:C.zone_play[3].action, cards:[...C.zone_play[3].cards]},
    },
    level: C.level,
    focus_player: C.focus_player,
    focus_play: C.focus_play,
  });
  if (C._history.length > C._maxHistory) C._history.shift();
}
function undoAction() {
  if (C.sim_mode) return;   // sim mode has its own state — undo used to rewrite builder hands underneath a live sim view
  if (C._history.length === 0) return;
  const s = C._history.pop();
  C.hands = s.hands;
  C.zone_play = s.zone_play;
  C.level = s.level;
  C.focus_player = s.focus_player;
  C.focus_play = s.focus_play;
  renderCustomAll();
}
function setLevel(val) {
  const clamped = Math.max(2, Math.min(14, val));
  if (clamped === C.level) return;   // no-op at the boundary: no empty undo entry
  pushUndoState();
  C.level = clamped;
  renderCustomAll();
}

// Ctrl+Z undo
document.addEventListener('keydown', e => {
  if (e.ctrlKey && e.key === 'z' && !e.target.closest('input,select,textarea')) {
    e.preventDefault(); undoAction();
  }
});

// Helpers
C.getCurrentPlayer = () => { for (let p=0;p<=3;p++) if (C.zone_play[p].action==='turn') return p; return 0; };
C.getTableCards = () => {
  // Find last 'play' action BEFORE 'turn' in counterclockwise order
  const turnP = C.getCurrentPlayer();
  for (let d=1; d<=3; d++) {
    const p = (turnP - d + 4) % 4;
    if (C.zone_play[p].action === 'play') return C.zone_play[p].cards;
    if (C.zone_play[p].action === 'turn') break;
  }
  return [];
};
C.getTablePlayer = () => {
  const turnP = C.getCurrentPlayer();
  for (let d=1; d<=3; d++) {
    const p = (turnP - d + 4) % 4;
    if (C.zone_play[p].action === 'play') return p;
    if (C.zone_play[p].action === 'turn') break;
  }
  return -1;
};
C.allAssignedCards = () => {
  const s = new Set();
  for (let p=0;p<=3;p++) for (const cid of C.hands[p]) s.add(cid);
  for (let p=0;p<=3;p++) for (const cid of (C.zone_play[p].cards||[])) s.add(cid);
  return s;
};
C.buildTrickActions = () => {
  // Build trick_actions array from zone_play for backend
  const turnP = C.getCurrentPlayer();
  const actions = [];
  // Walk backward from turnP to find leader
  let leader = turnP;
  for (let d=1; d<=3; d++) {
    const p = (turnP - d + 4) % 4;
    if (C.zone_play[p].action === 'turn') break;
    leader = p;
  }
  // Walk forward from leader to turnP
  for (let d=0; d<4; d++) {
    const p = (leader + d) % 4;
    actions.push({player:p, action:C.zone_play[p].action, cards:[...C.zone_play[p].cards]});
    if (p === turnP) break;
  }
  return actions;
};

// Pre-build card lookup: suit -> rank -> [card objects]
let allCardsBySR = {};
let allCardsById = {};

function buildCardLookup() {
  allCardsBySR = {};
  allCardsById = {};
  for (let i = 0; i < 108; i++) {
    const deckId = Math.floor(i / 54);
    const idx = i % 54;
    let suit, rankVal, rankName, suitName, isJoker;
    if (idx === 52) { suit = 4; rankVal = 15; rankName = 'SJ'; suitName = ''; isJoker = true; }
    else if (idx === 53) { suit = 4; rankVal = 16; rankName = 'BJ'; suitName = ''; isJoker = true; }
    else { suit = Math.floor(idx / 13); rankVal = (idx % 13) + 2; rankName = rankVal <= 10 ? String(rankVal) : {11:'J',12:'Q',13:'K',14:'A'}[rankVal]; suitName = {0:'C',1:'D',2:'H',3:'S'}[suit]; isJoker = false; }
    const card = {
      id: i, rank: rankVal, rank_name: rankName,
      suit: suit, suit_name: suitName,
      display: rankName + (suitName || ''),
      is_joker: isJoker, is_wild: false, deck: deckId,
    };
    if (!allCardsBySR[suit]) allCardsBySR[suit] = {};
    if (!allCardsBySR[suit][rankVal]) allCardsBySR[suit][rankVal] = [];
    allCardsBySR[suit][rankVal].push(card);
    allCardsById[i] = card;
  }
}
buildCardLookup();

function acCard(c) {
  const SC = {0:'♣',1:'♦',2:'♥',3:'♠',4:''};
  const sc = c.is_joker ? (c.rank_name==='SJ'?'joker-black':'joker-red') : 'suit-'+(c.suit_name || '');
  return `<div class="card ${sc}"><span class="card-rank">${c.rank_name}</span><span class="card-suit-big">${SC[c.suit]||''}</span></div>`;
}

// ==================================================================
// Card pool rendering
// ==================================================================
function renderCardPool() {
  const container = document.getElementById('card-pool');
  const suits = [
    {id: 3, name: '♠'},
    {id: 2, name: '♥'},
    {id: 1, name: '♦'},
    {id: 0, name: '♣'},
  ];
  const ranks = [14,13,12,11,10,9,8,7,6,5,4,3,2];
  const assigned = C.allAssignedCards();
  const tableCards = new Set(C.getTableCards());

  let html = '';
  for (const suit of suits) {
    html += `<div class="pool-suit-hdr">${suit.name}</div>`;
    for (const rank of ranks) {
      const cards = allCardsBySR[suit.id] && allCardsBySR[suit.id][rank] || [];
      for (const c of cards) {
        const isAssigned = assigned.has(c.id);
        const isTable = tableCards.has(c.id);
        const cls = 'pool-card' + (isAssigned ? (isTable ? ' table-card' : ' assigned') : '');
        const attrs = isAssigned ? '' : `data-cid="${c.id}" onclick="poolClick(${c.id},event)"`;
        html += `<span class="${cls}" ${attrs}>${acCard(c)}</span>`;
      }
    }
  }
  // Jokers
  html += '<div class="pool-suit-hdr">🃏</div>';
  for (const rank of [16, 15]) {
    const cards = allCardsBySR[4] && allCardsBySR[4][rank] || [];
    for (const c of cards) {
      const isAssigned = assigned.has(c.id);
      const isTable = tableCards.has(c.id);
      const cls = 'pool-card' + (isAssigned ? (isTable ? ' table-card' : ' assigned') : '');
      const attrs = isAssigned ? '' : `data-cid="${c.id}" onclick="poolClick(${c.id},event)"`;
      html += `<span class="${cls}" ${attrs}>${acCard(c)}</span>`;
    }
  }
  container.innerHTML = html;

  // Update stats
  let totalAssigned = assigned.size;
  let parts = [];
  for (let p = 0; p <= 3; p++) {
    parts.push('P'+p+'='+C.hands[p].length);
  }
  document.getElementById('pool-stats').textContent =
    '已分配 ' + parts.join(' ') + ' | ' + (108 - totalAssigned) + '/108';
}

// ==================================================================
// Assignment logic
// ==================================================================
function poolClick(cid, event) {
  if (C.allAssignedCards().has(cid)) return;
  if (C.focus_play === null && C.focus_player < 0) {
    // No target selected — the old code pushed an undo snapshot and did
    // nothing visible, so Ctrl+Z felt broken.
    alert('请先点击一个玩家区或出牌区，再从牌池选牌');
    return;
  }
  pushUndoState();

  if (C.focus_play !== null) {
    C.zone_play[C.focus_play].action = 'play';
    C.zone_play[C.focus_play].cards.push(cid);
  } else if (C.focus_player >= 0) {
    C.hands[C.focus_player].push(cid);
  }
  renderCustomAll();
}

function customFocus(pid, event) {
  event.stopPropagation();
  autoClearEmptyPlay();
  validatePlayCombos();
  C.focus_player = pid;
  C.focus_play = null;
  document.querySelectorAll('#custom-builder .player-zone').forEach(el => el.classList.remove('focused'));
  document.querySelectorAll('.cz-play-area').forEach(el => el.classList.remove('focused'));
  const zone = document.getElementById('cz-' + pid);
  if (zone) zone.classList.add('focused');
}

function customFocusPlay(pid, event) {
  event.stopPropagation();
  autoClearEmptyPlay();
  validatePlayCombos();
  C.focus_play = pid;
  C.focus_player = -1;
  if (C.zone_play[pid].action !== 'play') czSetPlay(pid, 'play');
  document.querySelectorAll('#custom-builder .player-zone').forEach(el => el.classList.remove('focused'));
  document.querySelectorAll('.cz-play-area').forEach(el => el.classList.remove('focused'));
  const pa = document.getElementById('czpa-' + pid);
  if (pa) pa.classList.add('focused');
}

function removeFromPlayer(pid, cid, event) {
  event.stopPropagation();
  pushUndoState();
  const idx = C.hands[pid].indexOf(cid);
  if (idx >= 0) C.hands[pid].splice(idx, 1);
  // Also remove from any zone's play cards
  for (let p = 0; p <= 3; p++) {
    const ai = (C.zone_play[p].cards||[]).indexOf(cid);
    if (ai >= 0) C.zone_play[p].cards.splice(ai, 1);
  }
  renderCustomAll();
}

function czSetPlay(pid, mode) {
  pushUndoState();
  // Clicking the active button toggles it off -> pass
  if (C.zone_play[pid].action === mode) mode = 'pass';
  C.zone_play[pid].action = mode;
  if (mode === 'turn') {
    // Only one 'turn' — clear all others
    for (let p = 0; p <= 3; p++) {
      if (p !== pid) C.zone_play[p].action = (C.zone_play[p].action === 'turn' ? 'pass' : C.zone_play[p].action);
    }
  }
  if (mode === 'pass' || mode === 'turn') C.zone_play[pid].cards = [];
  if (mode !== 'play' && C.focus_play === pid) C.focus_play = null;
  if (mode === 'play' && C.focus_play === null) C.focus_play = pid;
  renderCustomAll();
}

function czRemovePlayCard(pid, cid, event) {
  event.stopPropagation();
  pushUndoState();
  const cards = C.zone_play[pid].cards;
  const idx = cards.indexOf(cid);
  if (idx >= 0) cards.splice(idx, 1);
  renderCustomAll();
}

function czValidate() {
  // Find the 'turn' player
  let turnP = -1;
  for (let p = 0; p <= 3; p++) {
    if (C.zone_play[p].action === 'turn') {
      if (turnP >= 0) return {valid:false, reason:'多个玩家标记为轮到'};
      turnP = p;
    }
  }
  if (turnP < 0) return {valid:false, reason:'没有玩家标记为轮到'};

  // Walk backward from turnP to find non-turn actions
  let hasActions = false;
  for (let d = 1; d <= 3; d++) {
    const p = (turnP - d + 4) % 4;
    const a = C.zone_play[p].action;
    if (a === 'turn') return {valid:false, reason:'动作序列不连续'};
    if (a === 'play' || a === 'pass') hasActions = true;
  }
  // If no non-turn actions, it's a new trick — valid
  return {valid:true, reason: hasActions ? '' : '新一轮'};
}

function validatePlayCombos() {
  for (let p = 0; p <= 3; p++) {
    const zp = C.zone_play[p];
    if (zp.action !== 'play' || !zp.cards || zp.cards.length === 0) continue;
    fetch('/api/arena/check_combo', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({card_ids: [...zp.cards], level: C.level}),
    }).then(r => r.json()).then(data => {
      if (!data.valid) {
        const pa = document.getElementById('czpa-' + p);
        if (pa) {
          pa.classList.add('combo-error');
          setTimeout(() => pa.classList.remove('combo-error'), 1500);
        }
      }
    }).catch(() => {});   // best-effort visual hint — no unhandled rejection
  }
}

function autoClearEmptyPlay() {
  for (let p = 0; p <= 3; p++) {
    if (C.zone_play[p].action === 'play' && (!C.zone_play[p].cards || C.zone_play[p].cards.length === 0)) {
      C.zone_play[p].action = 'pass';
    }
  }
}

function customClearFocus(event) {
  autoClearEmptyPlay();
  validatePlayCombos();
  C.focus_player = -1;
  C.focus_play = null;
  document.querySelectorAll('#custom-builder .player-zone').forEach(el => el.classList.remove('focused'));
  document.querySelectorAll('.cz-play-area').forEach(el => el.classList.remove('focused'));
  renderCustomAll();
}

function customClearTrick() {
  pushUndoState();
  for (let p = 0; p <= 3; p++) {
    C.zone_play[p] = {action: (p === C.getCurrentPlayer() ? 'turn' : 'pass'), cards: []};
  }
  C.focus_play = null;
  renderCustomAll();
}

// ==================================================================
// Render helpers
// ==================================================================
function renderPlayAreas() {
  if (C.sim_mode) return;
  // Ensure toggle buttons are visible (undo sim mode hide)
  for (let p = 0; p <= 3; p++) {
    for (const mode of ['play','pass','turn']) {
      const btn = document.getElementById('czpa-' + mode + '-' + p);
      if (btn) btn.style.display = '';
    }
  }
  for (let p = 0; p <= 3; p++) {
    const zp = C.zone_play[p] || {action:'pass', cards:[]};
    // Toggle buttons
    for (const mode of ['play','pass','turn']) {
      const btn = document.getElementById('czpa-' + mode + '-' + p);
      if (btn) btn.classList.toggle('active', zp.action === mode);
    }
    // Play cards
    let pcHtml = '';
    if (zp.cards && zp.cards.length > 0) {
      const sorted = [...zp.cards].sort((a,b)=>{
        const ca=allCardsById[a],cb=allCardsById[b];
        if(!ca||!cb)return 0;
        if(ca.rank!==cb.rank)return cb.rank-ca.rank;
        return ca.suit-cb.suit;
      });
      for (const cid of sorted) {
        const c = allCardsById[cid];
        if (c) pcHtml += `<span onclick="czRemovePlayCard(${p},${cid},event)" title="点击移除">${acCard(c)}</span>`;
      }
    }
    document.getElementById('czpcard-' + p).innerHTML = pcHtml;
  }
}

function renderCustomAll() {
  renderCardPool();
  renderCustomZones();
  renderPlayAreas();
  renderCustomConfig();
}

function renderCustomZones() {
  if (C.sim_mode) return;
  for (let p = 0; p <= 3; p++) {
    const hand = C.hands[p] || [];
    document.getElementById('czcnt-' + p).textContent = hand.length + '张';
    const sorted = [...hand].sort((a, b) => {
      const ca = allCardsById[a], cb = allCardsById[b];
      if (!ca || !cb) return 0;
      if (ca.rank !== cb.rank) return cb.rank - ca.rank;
      return ca.suit - cb.suit;
    });
    let html = '';
    for (const cid of sorted) {
      const c = allCardsById[cid];
      if (c) {
        html += `<span onclick="removeFromPlayer(${p},${cid},event)" title="点击移除" style="display:inline-block">${acCard(c)}</span>`;
      }
    }
    document.getElementById('czhand-' + p).innerHTML = html;
  }
}

function renderCustomConfig() {
  // In sim mode the builder config panel no longer exists (renderSimState
  // replaced the center panel) — touching its nodes used to TypeError.
  if (C.sim_mode) return;
  document.getElementById('custom-level').textContent = C.level;
  // Validation indicator
  const v = czValidate();
  const vel = document.getElementById('cz-valid');
  if (vel) {
    vel.innerHTML = v.valid
      ? '<span style="color:#27ae60">✔ ' + (v.reason || '合法') + '</span>'
      : '<span style="color:#e74c3c">✘ ' + v.reason + '</span>';
  }
}

// ==================================================================
// Quick actions
// ==================================================================
function customRandomDeal() {
  pushUndoState();
  customClear(true);   // internal push skipped — one shuffle = one undo step
  const allIds = [];
  for (let i = 0; i < 108; i++) allIds.push(i);
  for (let i = allIds.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [allIds[i], allIds[j]] = [allIds[j], allIds[i]];
  }
  for (let p = 0; p <= 3; p++) {
    C.hands[p] = allIds.slice(p * 27, (p + 1) * 27);
  }
  renderCustomAll();
}

function customDealRemaining() {
  pushUndoState();
  const assigned = C.allAssignedCards();
  const remaining = [];
  for (let i = 0; i < 108; i++) {
    if (!assigned.has(i)) remaining.push(i);
  }
  for (let i = remaining.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [remaining[i], remaining[j]] = [remaining[j], remaining[i]];
  }
  const deficits = [];
  for (let p = 0; p <= 3; p++) {
    deficits.push(Math.max(0, 27 - C.hands[p].length));
  }
  let idx = 0;
  for (let p = 0; p <= 3; p++) {
    const take = Math.min(deficits[p], remaining.length - idx);
    if (take > 0) {
      C.hands[p].push(...remaining.slice(idx, idx + take));
      idx += take;
    }
  }
  renderCustomAll();
}

function customClear(skipUndo) {
  if (!skipUndo) pushUndoState();
  C.hands = {0:[], 1:[], 2:[], 3:[]};
  for (let p = 0; p <= 3; p++) C.zone_play[p] = {action:(p===0?'turn':'pass'), cards:[]};
  C.focus_play = null;
  renderCustomAll();
}

// ==================================================================
// Profiles
// ==================================================================
function setProfsC() {
  C.profs = [
    {id:'informed',label:'Informed'},
    {id:'round',label:'Round'},
    {id:'exact',label:'Exact',time_limit_ms:window.GUANDAN_PUBLIC_SERVICE?10000:20000},
    {id:'blind',label:'Blind'},
  ];
  renderProfsC();
}
function addProfC() { C.profs.push({id:'informed',label:'New'}); renderProfsC(); }
function rmProfC(i) { C.profs.splice(i,1); renderProfsC(); }
function upProfC(i,k,v) { C.profs[i][k]=v; if(k==='id' && v==='llm') for(const f of MODEL_INFO.llm.params) C.profs[i][f.key]=f.dflt; renderProfsC(); }

function renderProfsC() {
  const ids = ['informed','round','exact','blind','llm'];
  const opts = ids.map(id=>`<option value="${id}">${(MODEL_INFO[id]||{}).name||id}</option>`).join('');
  document.getElementById('profs-c').innerHTML = C.profs.map((p,i)=>{
    const sel = opts.replace(`value="${p.id}"`,`value="${p.id}" selected`);
    const preview = _paramPreview(p);
    return `<div class="prow"><div class="pn"><input type="text" value="${p.label||''}" onchange="upProfC(${i},'label',this.value)" placeholder="名称"><select onchange="upProfC(${i},'id',this.value);renderProfsC()">${sel}</select><button class="btn btn-gy btn-sm" style="padding:0 5px;font-size:0.7em" onclick="openModelPanel('C',${i},'${p.id}')" title="算法介绍与参数">ⓘ</button><button onclick="rmProfC(${i})">×</button></div>${preview?`<div class="param-preview">${preview}</div>`:''}</div>`;
  }).join('')+`<button class="btn btn-gy btn-sm" style="margin-top:2px" onclick="addProfC()">+ 模型</button>`;
}

// ==================================================================
// Model panel overrides for C tab
// ==================================================================
const _origOpenModelPanel = openModelPanel;
openModelPanel = function(tab, idx, modelId) {
  if (tab === 'C') {
    const info = MODEL_INFO[modelId];
    if (!info) return;
    _panelCtx = {tab: 'C', idx, modelId};
    const prof = C.profs[idx] || {};
    let html = `<h2>${info.name}<button onclick="closeModelPanel()">✕</button></h2>`;
    html += `<div style="color:#888;font-size:0.78em;margin-bottom:6px">${info.desc}</div>`;
    html += `<h3>算法流程</h3><div class="alg-flow">${info.flow}</div>`;
    html += `<h3>可调参数</h3><div class="param-grid">`;
    html += _renderParamGrid(info.params, prof, '');
    html += `</div>`;
    if (modelId === 'mc' || modelId === 'ismcts') {
      const innerId = prof.inner || 'informed';
      const innerInfo = MODEL_INFO[innerId];
      if (innerInfo) {
        html += `<h3>内层模型: ${innerInfo.name} 参数</h3><div class="param-grid">`;
        html += _renderParamGrid(innerInfo.params, prof, 'inner');
        html += `</div>`;
      }
      const enumId = prof.enumerator || 'full';
      const enumInfo = MODEL_INFO[enumId];
      if (enumInfo && enumInfo.params && enumInfo.params.length) {
        html += `<h3>枚举器: ${enumInfo.name} 参数</h3><div class="param-grid">`;
        html += _renderParamGrid(enumInfo.params, prof, 'enumerator');
        html += `</div>`;
      }
    }
    html += `<div class="panel-actions">
      <button class="btn btn-gy btn-sm" onclick="resetPanelParams()">重置默认</button>
      <button class="btn btn-gn btn-sm" onclick="applyPanelParams()">应用</button>
      <button class="btn btn-gy btn-sm" onclick="closeModelPanel()">关闭</button>
    </div>`;
    document.getElementById('mdl-panel').innerHTML = html;
    document.getElementById('mdl-overlay').classList.add('on');
  } else {
    _origOpenModelPanel(tab, idx, modelId);
  }
};

const _origApplyPanelParams = applyPanelParams;
applyPanelParams = function() {
  if (!_panelCtx) return;
  if (_panelCtx.tab === 'C') { renderProfsC(); closeModelPanel(); }
  else _origApplyPanelParams();
};

const _origUpdatePanelParam = updatePanelParam;
updatePanelParam = function(key, val) {
  if (!_panelCtx) return;
  if (_panelCtx.tab === 'C') {
    const prof = C.profs[_panelCtx.idx];
    if (!prof) return;
    const parts = key.split('.');
    let target = prof;
    for (let i = 0; i < parts.length - 1; i++) {
      if (target[parts[i]] === undefined) target[parts[i]] = {};
      target = target[parts[i]];
    }
    target[parts[parts.length - 1]] = val;
  } else _origUpdatePanelParam(key, val);
};

const _origStepPanelParam = stepPanelParam;
stepPanelParam = function(key, delta) {
  if (!_panelCtx) return;
  if (_panelCtx.tab === 'C') {
    const prof = C.profs[_panelCtx.idx];
    if (!prof) return;
    const parts = key.split('.');
    let target = prof;
    for (let i = 0; i < parts.length - 1; i++) {
      if (target[parts[i]] === undefined) target[parts[i]] = {};
      target = target[parts[i]];
    }
    const lastKey = parts[parts.length - 1];
    let dflt = 0;
    if (parts.length === 1) {
      dflt = MODEL_INFO[_panelCtx.modelId]?.params.find(p=>p.key===key)?.dflt || 0;
    } else {
      const subInfo = MODEL_INFO[parts[0]];
      if (subInfo) dflt = subInfo.params.find(p=>p.key===lastKey)?.dflt || 0;
    }
    const cur = target[lastKey] !== undefined ? target[lastKey] : dflt;
    target[lastKey] = Math.round((cur + delta) * 100) / 100;
    const inpId = 'pp-' + key.replace(/\./g, '-');
    const inp = document.getElementById(inpId);
    if (inp) inp.value = target[lastKey];
  } else _origStepPanelParam(key, delta);
};

const _origResetPanelParams = resetPanelParams;
resetPanelParams = function() {
  if (!_panelCtx) return;
  if (_panelCtx.tab === 'C') {
    const info = MODEL_INFO[_panelCtx.modelId];
    if (!info) return;
    const prof = C.profs[_panelCtx.idx];
    if (!prof) return;
    _resetParamsForInfo(info, prof, '');
    const modelId = _panelCtx.modelId;
    if (modelId === 'mc' || modelId === 'ismcts') {
      const innerInfo = MODEL_INFO[prof.inner || 'informed'];
      _resetParamsForInfo(innerInfo, prof, 'inner');
      const enumInfo = MODEL_INFO[prof.enumerator || 'full'];
      _resetParamsForInfo(enumInfo, prof, 'enumerator');
    }
  } else _origResetPanelParams();
};

// ==================================================================
// Load state from any simulator into the custom builder
// ==================================================================
function customLoadFromSim(simState) {
  // Kill any in-flight analysis first: its late finish used to clobber the
  // builder button labels and write results into the next sim's panel.
  if (C.running) stopC();
  // Extract hands from sim state
  C.hands = {0:[], 1:[], 2:[], 3:[]};
  if (simState.players) {
    for (let p = 0; p <= 3; p++) {
      const hand = simState.players[p]?.hand || [];
      C.hands[p] = hand.map(c => c.id);
    }
  }

  // Build zone_play from trick_history + current state
  for (let p = 0; p <= 3; p++) C.zone_play[p] = {action:'pass', cards:[]};
  const th = simState.trick_history || [];
  for (const entry of th) {
    if (entry.pass) {
      C.zone_play[entry.player] = {action:'pass', cards:[]};
    } else if (entry.combo) {
      C.zone_play[entry.player] = {action:'play', cards: entry.combo.cards.map(c => c.id)};
    }
  }
  const cp = simState.current_player || 0;
  C.zone_play[cp] = {action:'turn', cards:[]};

  C.level = simState.level || 2;
  C.sim_mode = false;
  C.focus_play = null;
  C.focus_player = 0;

  // Restore builder center panel
  const ctr = document.querySelector('#custom-builder .tbl-ctr > div');
  if (ctr && C._builder_panel) ctr.innerHTML = C._builder_panel;
  // Restore the start button label (finishC used to leave it as 分析)
  const btnAc = document.getElementById('btn-ac');
  if (btnAc) { btnAc.textContent = '开始推演'; btnAc.className = 'btn btn-gn'; btnAc.disabled = false; }

  switchTab('custom');
  renderCustomAll();
}

// ==================================================================
// Render simulator state into builder layout
// ==================================================================
function renderPlayState(pid, lastAction, currentPlayer, pcardId) {
  const pc = document.getElementById(pcardId);
  if (!pc) return;
  if (!lastAction) {
    pc.innerHTML = currentPlayer === pid
      ? '<span style="color:#27ae60;font-size:0.72em">轮到</span>' : '';
  } else if (lastAction.pass) {
    pc.innerHTML = '<span style="color:#e67e22;font-size:0.72em">过</span>';
  } else if (lastAction.combo) {
    pc.innerHTML = '<span style="color:#daa520;font-size:0.65em">'
      + (lastAction.combo.type_cn||lastAction.combo.type) + '</span> '
      + (lastAction.combo.cards||[]).map(ac).join('');
  }
}

function renderSimState(state) {
  const names = ['你','右家','对家','左家'];
  const pls = state.players || [];
  const th = state.trick_history || [];
  const cp = state.current_player;

  // Build last action per player from trick_history
  const lastAction = {};
  for (const e of th) { lastAction[e.player] = e; }

  // Update hand zones
  for (let p = 0; p <= 3; p++) {
    const pi = pls[p] || {};
    const cards = pi.hand || [];
    document.getElementById('czcnt-' + p).textContent = (pi.hand_size || cards.length) + '张';

    // Render hand cards
    const container = document.getElementById('czhand-' + p);
    if (cards.length) {
      const sorted = [...cards].sort((a,b)=>b.rank-a.rank||(a.suit||0)-(b.suit||0));
      let html = '';
      for (const c of sorted) {
        const sel = C.selected.has(c.id) ? ' selected' : '';
        const playable = cp===p ? ' clickable' : '';
        const click = cp===p ? ` data-cid="${c.id}" onclick="toggleArenaCardC(${c.id})"` : '';
        html += ac(c, sel+playable, click);
      }
      container.innerHTML = html;
    } else {
      container.innerHTML = '';
    }
  }

  // Update play areas with game state
  for (let p = 0; p <= 3; p++) {
    const pa = document.getElementById('czpa-' + p);
    if (!pa) continue;

    // Hide builder buttons in sim mode
    for (const mode of ['play','pass','turn']) {
      const btn = document.getElementById('czpa-' + mode + '-' + p);
      if (btn) btn.style.display = 'none';
    }
    pa.querySelectorAll('.czpa-btn').forEach(b => b.style.display = 'none');

    renderPlayState(p, lastAction[p], cp, 'czpcard-' + p);
  }

  // Update center panel for sim mode
  // Save builder panel HTML first time only
  if (C._builder_panel === undefined) C._builder_panel = document.querySelector('#custom-builder .tbl-ctr > div')?.innerHTML;
  const ctr = document.querySelector('#custom-builder .tbl-ctr > div');
  if (ctr) {
    ctr.innerHTML = `<div class="tinfo">级牌 <strong>Lv${state.level||2}</strong> · 回合${state.trick_number||1}</div>
      <div style="font-size:0.75em;color:#888;margin-top:2px">轮到: <b style="color:#daa520">${names[cp]}</b></div>
      ${state.can_pass ? '<div style="font-size:0.65em;color:#888;margin-bottom:3px">可过牌</div>' : ''}
      <div style="display:flex;gap:6px;justify-content:center;margin-top:4px">
        <button class="btn btn-gn btn-sm" onclick="manualPlayC()">出牌</button>
        ${state.can_pass ? '<button class="btn btn-gy btn-sm" onclick="manualPassC()">过牌</button>' : ''}
      </div>
      <div style="margin-top:6px;display:flex;gap:6px;justify-content:center">
        <button class="btn btn-g btn-sm" onclick="customAnalyze()">分析</button>
        <button class="btn btn-gy btn-sm" onclick="customLoadFromSim(C.simState)">编辑</button>
      </div>`;
  }
}

// ==================================================================
// Start simulation
// ==================================================================
// The side button is mode-dispatching: in builder mode it starts the sim,
// in sim mode it toggles the analysis (its label mirrors the center panel
// but they are separate DOM nodes — the label change alone used to leave
// it dead, clicking "分析" did nothing).
async function customStart() {
  if (C.sim_mode) { runC(); return; }
  if (C.starting) return;   // in-flight guard: double-click created orphan simulators
  if (C.running) stopC();   // old analysis must not leak into the new sim
  // Hard validation BEFORE submit: an illegal table combo used to be
  // silently dropped by the backend (its cards vanished from the game).
  const v = czValidate();
  if (!v.valid) { alert('无法开始推演: ' + v.reason); return; }
  for (let p = 0; p <= 3; p++) {
    const zp = C.zone_play[p];
    if (zp.action !== 'play' || !zp.cards || zp.cards.length === 0) continue;
    const ok = await new Promise(res => {
      fetch('/api/arena/check_combo', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({card_ids: [...zp.cards], level: C.level}),
      }).then(r => r.json()).then(d => res(!!d.valid)).catch(() => res(false));
    });
    if (!ok) { alert(`玩家 ${p + 1} 的出牌区不是合法牌型，请修正后再开始`); return; }
  }
  // Duplicate-card check (hands + trick action cards)
  const assigned = new Set();
  for (let p = 0; p <= 3; p++) {
    for (const cid of C.hands[p]) {
      if (assigned.has(cid)) {
        alert('错误: 牌 ' + cid + ' 重复分配!'); return;
      }
      assigned.add(cid);
    }
  }
  for (let p = 0; p <= 3; p++) {
    for (const cid of (C.zone_play[p].cards || [])) {
      if (assigned.has(cid)) {
        alert('错误: 桌面牌 ' + cid + ' 已分配!'); return;
      }
      assigned.add(cid);
    }
  }
  // Show what will happen to the unassigned pool cards
  const unassigned = 108 - assigned.size;
  // C.hands is a {0:[],1:[],2:[],3:[]} object — .map() on it threw a
  // TypeError before confirm() ever showed, bricking this button entirely.
  const handSummary = [0, 1, 2, 3].map(p => C.hands[p].length).join('/');
  if (!confirm(`开始推演？\n手牌: ${handSummary} 张\n未分配的 ${unassigned} 张牌将被视为「已打出」。\n级牌 Lv${C.level}`)) return;

  const body = {
    hands: {'0': C.hands[0], '1': C.hands[1], '2': C.hands[2], '3': C.hands[3]},
    table: C.getTableCards(),
    table_player: Math.max(0, C.getTablePlayer()),
    current_player: C.getCurrentPlayer(),
    level: C.level,
  };

  C.starting = true;
  const startBtn = document.getElementById('btn-ac');
  if (startBtn) { startBtn.disabled = true; startBtn.textContent = '初始化…'; }
  try {
    const r = await fetch('/api/arena/sim/init_custom', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
    });
    const state = await r.json().catch(() => ({}));
    if (!r.ok || state.error) { C.sim_mode = false; alert('初始化失败: ' + (state.error || ('HTTP ' + r.status))); return; }
    C.simState = state;
    C.simId = state.sim_id;
    C.res = [];
    C.selected.clear();
    document.getElementById('cres').innerHTML = '<span class="emp">点击分析</span>';
    document.getElementById('crcnt').textContent = '';

    // Switch to sim mode — reuse builder layout
    C.sim_mode = true;
    renderSimState(C.simState);
  } catch (e) {
    C.sim_mode = false;
    alert('请求失败: ' + e.message);
  } finally {
    C.starting = false;
    if (startBtn) {
      if (C.sim_mode) {
        // Sim mode reuses this button as 分析/停止 — the stale disabled
        // "初始化…" label used to survive the mode switch.
        startBtn.disabled = false;
        startBtn.textContent = '分析';
        startBtn.className = 'btn btn-g btn-sm';
      } else {
        startBtn.disabled = false;
        startBtn.textContent = '开始推演';
      }
    }
  }
}

// ==================================================================
// Sim step and analysis for custom tab
// ==================================================================
function toggleArenaCardC(cid) {
  if (C.selected.has(cid)) C.selected.delete(cid); else C.selected.add(cid);
  document.querySelectorAll(`#custom-builder .card[data-cid="${cid}"]`).forEach(el => {
    el.classList.toggle('selected', C.selected.has(cid));
  });
}

function manualPlayC() {
  if (!C.simId) return;
  if (C.selected.size === 0) { _simNoSelectionHint('cres'); return; }
  stepC(Array.from(C.selected), false);
}

function manualPassC() {
  if (!C.simId) return;
  stepC([], true);
}

async function stepC(cardIds, pass) {
  if (!C.simId) return;
  if (C.stepping) return;   // in-flight guard
  const hadRunning = !!(C.running && C.abort);
  if (hadRunning) stopC();
  C.stepping = true;
  C._suppressRender = true;
  C.res = [];
  const presEl = document.getElementById('cres');
  presEl.innerHTML = hadRunning ? '<div style="color:#e67e22;font-size:0.78em;padding:4px;margin-bottom:4px;background:rgba(230,126,34,0.08);border-radius:4px">已放弃等待中的分析</div>' : '<span class="emp">已执行，点击分析继续</span>';
  const crcntEl = document.getElementById('crcnt');
  if (crcntEl) crcntEl.textContent = '';

  try {
    const body = {sim_id: C.simId, pass: !!pass};
    if (!pass) body.card_ids = cardIds;
    const r = await fetch('/api/arena/sim/step', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    const newState = await r.json().catch(() => ({}));
    if (r.status === 404 || newState.error === 'Simulator not found') {
      // The sim expired or was evicted — clear the dead handle so the UI
      // stops firing every later action at a ghost (permanent mismatch).
      // Restore builder mode too: leaving sim_mode on kept the sidebar
      // button labeled 分析 (clicking it silently no-oped at the null
      // simId) and left dead 出牌/分析 buttons in the center panel.
      C.simId = null; C.simState = null;
      C.sim_mode = false;
      const ctrEl = document.querySelector('#custom-builder .tbl-ctr > div');
      if (ctrEl && C._builder_panel) ctrEl.innerHTML = C._builder_panel;
      const btnAc2 = document.getElementById('btn-ac');
      if (btnAc2) { btnAc2.textContent = '开始推演'; btnAc2.className = 'btn btn-gn'; btnAc2.disabled = false; }
      presEl.innerHTML = `<span style="color:#e74c3c;font-size:0.82em">模拟器已过期 — 牌局已恢复为编辑状态，可重新开始推演</span>`;
      return;
    }
    if (newState.error) {
      presEl.innerHTML = `<span style="color:#e74c3c;font-size:0.82em">${newState.error}</span>` + presEl.innerHTML;
      return;
    }
    C.simState = newState;
    C.selected.clear();
    renderSimState(C.simState);
  } catch (e) {
    presEl.innerHTML = `<span style="color:#e74c3c;font-size:0.82em">请求失败: ${e.message}</span>` + presEl.innerHTML;
  } finally {
    C.stepping = false;
    C._suppressRender = false;
  }
}

async function runC() {
  if (!C.simId) return;
  if (C.running) { stopC(); return; }
  C.running=true; C.res=[]; C.abort=new AbortController();
  // Epoch guard: rebuilding the sim (编辑→重新开始推演) invalidates results
  // from the old one — late responses used to pollute the new sim's panel.
  C.runSeq = (C.runSeq||0) + 1;
  const seq = C.runSeq;
  document.getElementById('cres').innerHTML=''; const btn=document.getElementById('btn-ac');
  if (btn) { btn.textContent='停止'; btn.className='btn btn-red btn-sm'; }
  const models = C.profs.map(p=>{const m={id:p.id,label:p.label};for(const k of Object.keys(p)){if(k!=='id'&&k!=='label')m[k]=p[k];}return m;});
  const crcntEl = document.getElementById('crcnt');
  if (crcntEl) crcntEl.textContent=`(0/${models.length})`;
  // Serial like runT: per-request game_logger.clear() clobbers parallel
  // debug logs; parallelism also made stale-response ordering unpredictable.
  for (const m of models) {
    try {
      const r = await fetch('/api/arena/sim/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sim_id:C.simId,models:[m]}),signal:C.abort.signal});
      if (seq !== C.runSeq) return;
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        C.res.push({model_id:m.id,model_name:m.label||m.id,error:d.error||('HTTP '+r.status)});
      }
      else { const d=await r.json(); if(d.results)C.res.push(...d.results); }
    } catch(e) { if(e.name!=='AbortError') C.res.push({model_id:m.id,model_name:m.label||m.id,error:e.message}); }
    if (seq !== C.runSeq) return;
    renderResC(); const c2=document.getElementById('crcnt'); if (c2) c2.textContent=`(${C.res.length}/${models.length})`;
  }
  if (seq !== C.runSeq) return;
  finishC();
}
function stopC() { C.runSeq = (C.runSeq||0) + 1; if(C.abort){C.abort.abort();C.abort=null;} finishC(); }
function finishC() {
  C.running=false;
  const btn=document.getElementById('btn-ac');
  if (!btn) return;   // sim mode replaced the panel — no button to fix
  if (C.sim_mode) { btn.textContent='分析'; btn.className='btn btn-gn btn-sm'; btn.disabled=false; }
  else { btn.textContent='开始推演'; btn.className='btn btn-gn'; btn.disabled=false; }
}

function renderResC() {
  if (C._suppressRender) return;
  const el=document.getElementById('cres'); if(!C.res.length){el.innerHTML='<span class="emp">无结果</span>';return;}
  const openModels = new Set();
  el.querySelectorAll('.mres .mcand[open]').forEach(d => {
    const mn = d.closest('.mres')?.querySelector('.mn')?.textContent;
    if (mn) openModels.add(mn);
  });
  el.innerHTML = C.res.map(r=>{
    if(r.error) return `<div class="mres"><div class="mn">${r.model_name||r.model_id}</div><div class="me">${r.error}</div></div>`;
    const m=r.metrics||{},ch=r.choice;
    const isPass = r.pass_chosen;
    const chCards = ch?ch.card_ids||[]:[];
    let chH = isPass?'<span style="color:#e67e22;font-weight:bold">过牌</span>':(ch?`<span class="combo-tag" style="background:#daa520;color:#222;padding:1px 4px;border-radius:3px;font-size:0.7em">${ch.combo_type||'?'}</span> ${(ch.cards||[]).join(' ')}`:'?');
    let stepBtn = `<button class="btn btn-gn btn-sm" onclick="stepC(${JSON.stringify(chCards)},${isPass})" style="margin-left:6px">执行</button>`;
    const cds=r.candidates||[];
    const mn = r.model_name||r.model_id;
    const openAttr = openModels.has(mn) ? ' open' : '';
    let cdHtml = cds.length?`<details class="mcand"${openAttr}><summary>候选 (${cds.length})</summary>`+cds.map((c,i)=>{const best=i===0;const cad=c.card_ids||[];const isCp=c.combo_type==='PASS';
      const detHtml = _renderDetail(c.detail, r.model_id);
      return `<div class="crow${best?' best':''}"><div class="cr-main">${isCp?'<span style="color:#e67e22;font-weight:bold">过牌</span>':`<span class="combo-tag" style="background:#daa520;color:#222;padding:1px 2px;border-radius:2px;font-size:0.62em">${c.combo_type||'?'}</span> ${(c.cards||[]).join(' ')}`}<span style="color:#aaa;font-size:0.78em;margin-left:auto">${c.score!=null?c.score.toFixed(1):''}${c.win_rate!=null?' | '+(c.win_rate*100).toFixed(1)+'%':''}</span><button class="btn btn-gn btn-sm" onclick="stepC(${JSON.stringify(cad)},${isCp})" style="margin-left:4px;font-size:0.65em;padding:1px 5px">执行</button></div>${detHtml?`<div class="cr-detail">${detHtml}</div>`:''}</div>`}).join('')+'</details>':'';
    return `<div class="mres"><div class="mh"><span class="mn">${mn}</span><span class="mt">${m.elapsed_ms!=null?m.elapsed_ms.toFixed(0)+'ms':''}${m.timed_out?' ⚠':''}</span></div><div class="mc">${chH} ${ch&&ch.score!=null?`<span class="mw">${ch.score.toFixed(1)}</span>`:''} ${ch&&ch.win_rate!=null?`<span class="mw">${(ch.win_rate*100).toFixed(1)}%</span>`:''} ${stepBtn}</div>${LLMUI.metrics(m)}${cdHtml}</div>`;
  }).join('');
}

function customAnalyze() {
  runC();
}

// ==================================================================


init();
