// ==================================================================
// Eval Lab — 评估实验室
// 场景基准 / 自对弈 / 循环赛 Elo / 生成题库
// ==================================================================

// NOTE: default params here are the "honest" self-play defaults — low sample
// counts / short time caps so a match completes in reasonable wall-clock time.
// The match result JSON records the exact params used; nothing is hidden.
const MODEL_PARAMS = {
  blind: [],
  random: [
    { key: 'pass_prob', label: '过牌率', dflt: 0.3,
      hint: '噪声下限：任何模型赢不过它，说明其选择不含信息（不是“弱”而是“噪声”）' },
  ],
  mc: [
    { key: 'num_samples', label: '样本', dflt: 8 },
    { key: 'time_limit_ms', label: '时限ms', dflt: 500 },
    { key: 'inner', label: '内层', dflt: 'fast', opts: ['fast', 'blind', 'informed', 'round', 'exact'],
      hint: 'fast = 面板 PASS 旗舰内层（27.8：6 显著增益/0 回归）；informed 在响应决策上显著为害' },
    { key: 'enumerator', label: '枚举', dflt: 'top_n', opts: ['full', 'top_n', 'memory'] },
    { key: 'crn_enabled', label: 'CRN', dflt: 'True', opts: ['True', 'False'] },
    { key: 'two_stage', label: '两阶段', dflt: 'False', opts: ['True', 'False'] },
    { key: 'refine_top_k', label: '精评数', dflt: 8 },
    { key: 'selector', label: '分配', dflt: 'uniform', opts: ['uniform', 'sequential_halving'],
      hint: 'SH 两个基准都略优但不显著（残局 regret −0.11 [-0.32,+0.04]）' },
    { key: 'reward', label: '收益', dflt: 'binary', opts: ['binary', 'graded'],
      hint: '实测 graded 与 binary 在残局200点/中局48点上逐点相同（近乎排序等价）' },
    { key: 'fusion_depth', label: '融合层', dflt: 0,
      hint: 'rollout 前 k 层改用公共信息策略；实测中性偏负，默认 0' },
    { key: 'exact_below_cards', label: '精确叶', dflt: 0,
      hint: '剩余总牌数≤此值时用精确极小化极大代替 rollout；残局 regret 0.645→0.345（默认0=关）' },
    { key: 'exact_time_limit_ms', label: '叶时限', dflt: 2000,
      hint: '单个精确叶搜索的墙钟上限' },
  ],
  ismcts: [
    { key: 'max_iterations', label: '迭代', dflt: 80 },
    { key: 'time_limit_ms', label: '时限ms', dflt: 300 },
    { key: 'inner', label: '内层', dflt: 'blind', opts: ['fast', 'blind', 'informed', 'round', 'exact'] },
    { key: 'enumerator', label: '枚举', dflt: 'full', opts: ['full', 'top_n', 'memory'] },
    { key: 'rollout_depth', label: '截断', dflt: 0 },
  ],
  llm: [
    { key: 'model', label: '模型', dflt: 'deepseek-chat', opts: ['deepseek-chat', 'deepseek-reasoner'] },
    { key: 'mode', label: '模式', dflt: 'candidate', opts: ['candidate', 'free'] },
    { key: 'temperature', label: '温度', dflt: 0.3 },
  ],
  'danlm-bot': [
    { key: 'bot', label: '上游bot', dflt: 'fin-njupt-guandan-ai', opts: [
      'fin-njupt-guandan-ai', 'fin-xishang-tech', 'fin-caiji', 'fin-go-go-go',
      'part-youre-right', '2nd-egg-pancake', 'fin-egg-expert', 'fin-guanglan-iot',
    ] },
    { key: 'fallback', label: '回退', dflt: 'safe', opts: ['safe', 'pass'] },
  ],
};

let E = {
  mode: 'benchmark',
  // modelDefaults() is hoisted, so it's safe to call during this literal init.
  // Without it MC would fall back to backend defaults (128 samples / 10s /
  // informed inner) and a default self-play run would look frozen.
  models: [{ id: 'blind', label: 'Blind', params: modelDefaults('blind') },
           { id: 'mc', label: 'MC', params: modelDefaults('mc') }],
  matchA: 0, matchB: 1,
  nGames: 3, seed: 0, timeoutMs: 75000, maxWorkers: 1,
  maxScenarios: 0,
  genN: 50, genMaxCards: 4, genSeed: 0, genTimeLimit: 5000,
  tunerCands: 12, tunerGames: 8, tunerSeconds: 600, tunerWorkers: window.GUANDAN_PUBLIC_SERVICE ? 1 : 2, tunerSeed: 7000,
  jobTimer: null,
  jobStart: null,
  jobId: null,     // currently running job (for stop)
  jobRetries: 0,   // transient poll-failure retry counter
};

function escapeHtml(t) {
  const d = document.createElement('div'); d.textContent = t == null ? '' : String(t); return d.innerHTML;
}

function modelDefaults(id) {
  const p = {};
  for (const f of (MODEL_PARAMS[id] || [])) p[f.key] = f.dflt;
  return p;
}

// ==================================================================
// Init
// ==================================================================
async function init() {
  try {
    const llm = await LLMUI.ready;
    MODEL_PARAMS.llm = LLMUI.fields(llm).map(f => ({...f, opts:f.opts ? Object.keys(f.opts) : undefined}));
    const r = await fetch('/api/eval/scenarios');
    const d = await r.json();
    const c = d.counts || {};
    document.getElementById('scenario-counts').textContent =
      '题库 ' + (c.total || 0) + ' 条（' + Object.entries(c.by_source || {}).map(([k, v]) => k + ' ' + v).join(' · ') + '）';
  } catch (e) { /* silent */ }
  renderModelPicker();
  renderParamPanel();
}

function setMode(mode) {
  // Refuse to silently kill a running job: a 10-minute tuner used to die
  // just because the user clicked 历史. Same-tab clicks count too — they
  // used to skip the confirm and cancel the job with zero feedback.
  if (E.jobId && !confirm('有任务正在运行，切换页签会停止它。继续？')) return;
  // Silent cancel: clear E.jobId FIRST so the pending poll's stale-guard
  // swallows it — otherwise the "已停止" branch repaints the panel right
  // after setMode resets it (the ghost-message flash).
  if (E.jobTimer) { clearTimeout(E.jobTimer); E.jobTimer = null; }
  if (E.jobId) {
    const jid = E.jobId;
    E.jobId = null;
    fetch('/api/eval/jobs/' + jid + '/cancel', { method: 'POST' }).catch(() => {});
    renderParamPanel();
  }
  E.mode = mode;
  document.querySelectorAll('.etab').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
  document.getElementById('match-pick').style.display = (mode === 'match') ? '' : 'none';
  // The model picker drives benchmark/match/roundrobin only; tuner uses its
  // own reference lineup and history is read-only.
  const modelSect = document.getElementById('model-picker').closest('.sect');
  if (modelSect) modelSect.style.display = (mode === 'tuner' || mode === 'history' || mode === 'charts') ? 'none' : '';
  if (mode === 'match') renderMatchPicker();
  if (mode === 'history') { renderParamPanel(); renderHistory(); return; }
  if (mode === 'charts') { renderParamPanel(); renderBenchmarkCharts(); return; }
  renderParamPanel();
  document.getElementById('eval-result').innerHTML = '<div class="emp">选择评估类型并运行</div>';
}

// ==================================================================
// Model picker
// ==================================================================
function renderModelPicker() {
  const opts = Object.keys(MODEL_PARAMS).map(id => `<option value="${id}">${id}</option>`).join('');
  document.getElementById('model-picker').innerHTML = E.models.map((m, i) => {
    const sel = opts.replace(`value="${m.id}"`, `value="${m.id}" selected`);
    const params = MODEL_PARAMS[m.id] || [];
    let ph = '';
    if (params.length) {
      ph = '<div class="mparams">' + params.map(f => {
        // hint = the measured verdict for this knob (teaching text), shown on
        // hover; a knob whose measurements are negative says so here.
        const tip = f.hint ? ` title="${escapeHtml(f.hint)}"` : '';
        if (f.type === 'text') {
          return `<label>${f.label}<input type="text" value="${LLMUI.escape(m.params[f.key] || '')}" onchange="upModelParam(${i},'${f.key}',this.value)"></label>`;
        }
        if (f.opts) {
          const o = f.opts.map(v => `<option value="${v}"${String(m.params[f.key]) === v ? ' selected' : ''}>${v}</option>`).join('');
          return `<label${tip}>${f.label}<select onchange="upModelParam(${i},'${f.key}',this.value)">${o}</select></label>`;
        }
        return `<label${tip}>${f.label}<input type="number" step="${f.key === 'temperature' ? 0.1 : 1}" value="${m.params[f.key]}" onchange="upModelParam(${i},'${f.key}',parseFloat(this.value))"></label>`;
      }).join('') + '</div>';
    }
    return `<div class="mrow">
      <select onchange="chgModel(${i},this.value)">${sel}</select>
      <input type="text" class="mlabel" value="${escapeHtml(m.label)}" placeholder="名称" onchange="upModel(${i},'label',this.value)">
      <button class="btn btn-gy" onclick="rmModel(${i})">×</button>
      ${ph}
    </div>`;
  }).join('') + `<button class="btn" onclick="addModel()">+ 模型</button>`;
}

function addModel() {
  const id = 'blind';
  E.models.push({ id, label: id, params: modelDefaults(id) });
  renderModelPicker();
}
function rmModel(i) {
  E.models.splice(i, 1);
  // Keep A/B picks pointing at real rows — a stale index used to silently
  // send the wrong (or a default-substituted) model for matches.
  const last = Math.max(0, E.models.length - 1);
  E.matchA = Math.min(E.matchA, last);
  E.matchB = Math.min(E.matchB, last);
  renderModelPicker();
  if (E.mode === 'match') renderMatchPicker();
}
function upModel(i, k, v) { E.models[i][k] = v; renderModelPicker(); }
function upModelParam(i, k, v) { E.models[i].params[k] = v; }
function chgModel(i, id) {
  if (E.models[i].label.toLowerCase() === E.models[i].id.toLowerCase()) E.models[i].label = id === 'llm' ? 'LLM' : id;
  E.models[i].id = id;
  E.models[i].params = modelDefaults(id);
  if (id === 'llm') { E.timeoutMs = Math.max(E.timeoutMs, 75000); renderParamPanel(); }
  renderModelPicker();
}

function renderMatchPicker() {
  // Explicit `selected` marks: rebuilding the picker used to reset both
  // selects to the first option while E.matchA/matchB kept the real values.
  const opts = E.models.map((m, i) =>
    `<option value="${i}"${i === E.matchA ? ' selected' : ''}>${escapeHtml(m.label || m.id)}</option>`).join('');
  const optsB = E.models.map((m, i) =>
    `<option value="${i}"${i === E.matchB ? ' selected' : ''}>${escapeHtml(m.label || m.id)}</option>`).join('');
  document.getElementById('match-picker').innerHTML =
    `<div class="param-row"><span>A（坐 0/2）</span><select onchange="E.matchA=+this.value">${opts}</select></div>` +
    `<div class="param-row"><span>B（坐 1/3）</span><select onchange="E.matchB=+this.value">${optsB}</select></div>`;
}

// ==================================================================
// Param panel
// ==================================================================
function renderParamPanel() {
  if (E.mode === 'history' || E.mode === 'charts') {
    document.getElementById('param-panel').innerHTML = E.mode === 'charts'
      ? '<span class="emp">图表为只读视图（右侧「↻ 刷新」重取）</span>'
      : '<span class="emp">历史为只读视图</span>';
    document.getElementById('run-panel').innerHTML = '';
    return;
  }
  let h = '';
  if (E.mode === 'match' || E.mode === 'roundrobin') {
    h += `<div class="param-row"><span>局数</span><input type="number" value="${E.nGames}" onchange="E.nGames=+this.value"></div>`;
    h += `<div class="param-row"><span>种子</span><input type="number" value="${E.seed}" onchange="E.seed=+this.value"></div>`;
    h += `<div class="param-row"><span>超时ms</span><input type="number" value="${E.timeoutMs}" onchange="E.timeoutMs=+this.value"></div>`;
    h += `<div class="param-row"><span>并行</span><input type="number" value="${E.maxWorkers}" onchange="E.maxWorkers=+this.value" title=">1 时走多进程：每局独立 seed、结果与串行完全一致；live 面板按局汇报而非逐步"></div>`;
  } else if (E.mode === 'benchmark') {
    h += `<div class="param-row"><span>最大场景数</span><input type="number" value="${E.maxScenarios}" onchange="E.maxScenarios=+this.value" title="0=全部"></div>`;
  } else if (E.mode === 'generate') {
    h += `<div class="param-row"><span>数量</span><input type="number" value="${E.genN}" onchange="E.genN=+this.value"></div>`;
    h += `<div class="param-row"><span>每家最多张</span><input type="number" value="${E.genMaxCards}" onchange="E.genMaxCards=+this.value"></div>`;
    h += `<div class="param-row"><span>种子</span><input type="number" value="${E.genSeed}" onchange="E.genSeed=+this.value"></div>`;
    h += `<div class="param-row"><span>求解时限ms</span><input type="number" value="${E.genTimeLimit}" onchange="E.genTimeLimit=+this.value"></div>`;
  } else if (E.mode === 'tuner') {
    h += `<div class="param-row"><span>候选数</span><input type="number" value="${E.tunerCands}" onchange="E.tunerCands=+this.value" title="粗搜候选组数"></div>`;
    h += `<div class="param-row"><span>每组局数</span><input type="number" value="${E.tunerGames}" onchange="E.tunerGames=+this.value" title="每组权重打多少局定胜率"></div>`;
    h += `<div class="param-row"><span>预算秒</span><input type="number" value="${E.tunerSeconds}" onchange="E.tunerSeconds=+this.value" title="硬性墙钟上限，到了就停"></div>`;
    h += `<div class="param-row"><span>并行</span><input type="number" value="${E.tunerWorkers}" onchange="E.tunerWorkers=+this.value"></div>`;
    h += `<div class="param-row"><span>种子</span><input type="number" value="${E.tunerSeed}" onchange="E.tunerSeed=+this.value"></div>`;
  }
  document.getElementById('param-panel').innerHTML = h || '<span class="emp">无参数</span>';

  let btn = '';
  // The run button is disabled while a job is active — re-clicking used to
  // POST a new job that silently cancelled the running one.
  const runBtn = (label, fn, extra) =>
    `<button class="btn btn-gn" onclick="${fn}()"${E.jobId ? ' disabled title="有任务正在运行"' : ''}>${label}</button>${extra || ''}`;
  if (E.mode === 'benchmark') btn = runBtn('运行基准', 'runBenchmark');
  else if (E.mode === 'match') btn = runBtn('开始自对弈', 'runMatch');
  else if (E.mode === 'roundrobin') btn = runBtn('开始循环赛', 'runRoundRobin');
  else if (E.mode === 'generate') btn = runBtn('生成题库', 'runGenerate');
  else if (E.mode === 'tuner') btn = runBtn('开始调参', 'runTuner');
  // Stop only once a REAL job id exists — during the 'pending' optimistic
  // lock there is nothing to cancel, and a click used to 404-cancel
  // /jobs/pending while the actual request was still in flight.
  const stop = (E.jobId && E.jobId !== 'pending')
    ? `<button class="btn btn-red" onclick="stopJob()">停止</button>` : '';
  document.getElementById('run-panel').innerHTML = `<div style="display:flex;gap:6px">${btn}${stop}</div>`;
}

function collectModels() {
  return E.models.map(m => ({ id: m.id, label: m.label, ...(m.params || {}) }));
}

// ==================================================================
// Run — benchmark (async job)
// ==================================================================
async function runBenchmark() {
  const el = document.getElementById('eval-result');
  if (E.jobId) return;
  if (!E.models.length) { el.innerHTML = '<div class="bad">请先添加至少一个模型</div>'; return; }
  if (!_lockJobId()) return;
  el.innerHTML = '<div class="running">启动基准…</div>';
  const body = { models: collectModels(), max_scenarios: E.maxScenarios };
  const d = await postJob('/api/eval/benchmark', body, el);
  if (!d || !d.job_id) { _unlockJobId(); return; }   // postJob already reported the error
  startJob(d.job_id, renderBenchmark);
}

function renderBenchmark(d) {
  const sum = d.summary || [], res = d.results || [];
  const ciTxt = s => (s.wilson ? ` <span class="mono">[${s.wilson[0]}–${s.wilson[1]}]</span>` : '');
  let h = '<h3>排行榜</h3><table class="ev"><tr><th>模型</th><th>准确率</th><th>正确/总数</th><th>平均</th></tr>' +
    sum.map(s => `<tr><td>${escapeHtml(s.model_name)}</td><td class="${s.accuracy >= 80 ? 'ok' : 'bad'}">${s.accuracy}%${ciTxt(s)}</td><td>${s.correct}/${s.total}</td><td>${s.avg_ms}ms</td></tr>`).join('') + '</table>';
  // per-scenario matrix
  const models = sum.map(s => s.model);
  const bySc = {};
  for (const r of res) { bySc[r.scenario_id] = bySc[r.scenario_id] || {}; bySc[r.scenario_id][r.model] = r.correct; }
  h += '<h3>逐场景</h3><table class="ev"><tr><th>场景</th>' + models.map(m => `<th>${escapeHtml(m)}</th>`).join('') + '</tr>';
  for (const sid of Object.keys(bySc)) {
    h += `<tr><td>${escapeHtml(sid)}</td>` + models.map(m => {
      const v = bySc[sid][m];
      return `<td class="${v ? 'ok' : 'bad'}">${v === undefined ? '?' : (v ? 'OK' : 'XX')}</td>`;
    }).join('') + '</tr>';
  }
  h += '</table>';
  for (const s of sum.filter(s=>s.llm_counts)) {
    const c = s.llm_counts;
    h += `<p>${escapeHtml(s.model_name)} · 实际模型 ${escapeHtml((s.actual_models||[]).join(', '))} · 真实LLM ${c.llm} · 缓存 ${c.cache} · 回退/失败 ${c.fallback} · 强制过牌 ${c.forced} · ${s.tokens} tokens · 费用未知</p>`;
  }
  h += res.filter(r=>r.metrics?.provider).map(r=>`<details><summary>${escapeHtml(r.scenario_name)} · ${r.elapsed_ms}ms</summary>${LLMUI.metrics(r.metrics)}</details>`).join('');
  document.getElementById('eval-result').innerHTML = h;
}

// Optimistic lock: E.jobId is set BEFORE the POST so a double-click can't
// fire two jobs (the second click now sees a busy E.jobId). Cleared when
// the start fails.
function _lockJobId() {
  if (E.jobId) return false;
  E.jobId = 'pending';
  renderParamPanel();
  return true;
}
function _unlockJobId() {
  if (E.jobId === 'pending') { E.jobId = null; renderParamPanel(); }
}

// ==================================================================
// Run — match / round-robin / generate (async)
// ==================================================================
async function runMatch() {
  const el = document.getElementById('eval-result');
  if (E.jobId) return;
  if (E.models.length < 2 || E.matchA === E.matchB) {
    el.innerHTML = '<div class="bad">自对弈需要两个不同的模型（左侧「+ 模型」添加）</div>';
    return;
  }
  if (!_lockJobId()) return;
  el.innerHTML = '<div class="running">启动自对弈…</div>';
  const body = { a: collectModels()[E.matchA], b: collectModels()[E.matchB], n_games: E.nGames, seed: E.seed, agent_timeout_ms: E.timeoutMs, max_workers: E.maxWorkers };
  const d = await postJob('/api/eval/match', body, el);
  if (!d || !d.job_id) { _unlockJobId(); return; }
  startJob(d.job_id, renderMatch);
}

async function runRoundRobin() {
  const el = document.getElementById('eval-result');
  if (E.jobId) return;
  if (E.models.length < 2) { el.innerHTML = '<div class="bad">循环赛至少需要两个模型</div>'; return; }
  if (!_lockJobId()) return;
  el.innerHTML = '<div class="running">启动循环赛…</div>';
  const body = { models: collectModels(), n_games: E.nGames, seed: E.seed, agent_timeout_ms: E.timeoutMs, max_workers: E.maxWorkers };
  const d = await postJob('/api/eval/round_robin', body, el);
  if (!d || !d.job_id) { _unlockJobId(); return; }
  startJob(d.job_id, renderRoundRobin);
}

async function runGenerate() {
  const el = document.getElementById('eval-result');
  if (E.jobId) return;
  if (!_lockJobId()) return;
  el.innerHTML = '<div class="running">生成题库中（精确解标注，可能较慢）…</div>';
  const body = { n: E.genN, max_cards: E.genMaxCards, seed: E.genSeed, time_limit_ms: E.genTimeLimit };
  const d = await postJob('/api/eval/scenarios/generate', body, el);
  if (!d || !d.job_id) { _unlockJobId(); return; }
  startJob(d.job_id, renderGenerate);
}

// ==================================================================
// Tuner (stage 4.3)
// ==================================================================

async function runTuner() {
  const el = document.getElementById('eval-result');
  if (E.jobId) return;
  if (!_lockJobId()) return;
  el.innerHTML = '<div class="running">启动调参（随机搜索 + 局部细化）…</div>';
  const body = { max_candidates: E.tunerCands, games_per_candidate: E.tunerGames,
                 max_seconds: E.tunerSeconds, max_workers: E.tunerWorkers, seed: E.tunerSeed };
  const d = await postJob('/api/eval/tuner', body, el);
  if (!d || !d.job_id) { _unlockJobId(); return; }
  startJob(d.job_id, renderTunerResult);
}

function renderTunerLive(d, det) {
  const phase = det.phase === 'refine' ? '细化' : '粗搜';
  const bw = det.best_weights || {};
  const wTxt = Object.entries(bw).map(([k, v]) => `${k}=${v}`).join(' · ') || '—';
  return `<div class="job-running">
    ${progressHead(d.progress, `${phase} ${det.done}/${det.of} · 当前最优胜率 ${((det.best_wr || 0) * 100).toFixed(1)}%`)}
    <h3>当前最优权重</h3><div class="mono" style="font-size:0.75em;word-break:break-all">${escapeHtml(wTxt)}</div>
    <h3>最近试验</h3><table class="ev"><tr><th>胜率</th><th>Wilson 区间</th><th>局数</th></tr>
    ${(det.trials || []).slice().reverse().map(t => `<tr><td>${(t.win_rate * 100).toFixed(1)}%</td><td class="mono">[${t.wilson[0]}–${t.wilson[1]}]</td><td>${t.games}</td></tr>`).join('')}</table>
  </div>`;
}

function renderTunerResult(res) {
  const b = res.best || {};
  const verdictTxt = res.verdict === 'effective' ? '<span class="badge badge-green">有效（Wilson 下界 &gt; 50%）</span>'
    : res.verdict === 'inconclusive' ? '<span class="badge badge-gray">不确定（区间跨 50%）</span>'
    : `<span class="badge badge-gray">${escapeHtml(res.verdict || '-')}</span>`;
  const stopped = res.budget?.stopped_early
    ? ' <span class="badge badge-gray">已按请求提前停止（非完整搜索）</span>' : '';
  let h = `<h3>调参${res.budget?.stopped_early ? '已停止' : '完成'}</h3><div>${verdictTxt}${stopped} <span class="mono">最优胜率 ${((b.win_rate || 0) * 100).toFixed(1)}% [${(b.wilson || [0, 0])[0]}–${(b.wilson || [0, 0])[1]}]（${b.wins || 0}/${b.games || 0} 局）</span></div>`;
  h += `<div class="emp" style="text-align:left;padding:6px 0">随机搜索 + 局部细化，非全局最优；预算 ${res.budget?.elapsed_s ?? '?'}s，种子 ${res.budget?.base_seed}</div>`;
  h += '<h3>最优权重</h3><table class="ev"><tr><th>参数</th><th>取值</th><th>搜索范围</th></tr>' +
    Object.entries(b.weights || {}).map(([k, v]) =>
      `<tr><td>${escapeHtml(k)}</td><td class="mono">${v}</td><td class="mono">[${(res.search_space[k] || [])[0]}, ${(res.search_space[k] || [])[1]}]</td></tr>`).join('') + '</table>';
  h += '<h3>全部试验</h3><table class="ev"><tr><th>#</th><th>胜率</th><th>Wilson</th><th>胜/负</th><th>seed</th></tr>' +
    (res.trials || []).map((t, i) => `<tr><td>${i + 1}</td><td>${(t.win_rate * 100).toFixed(1)}%</td><td class="mono">[${t.wilson[0]}–${t.wilson[1]}]</td><td>${t.wins}/${t.losses}</td><td class="mono">${t.seed}</td></tr>`).join('') + '</table>';
  // A hard-cancelled tuner never reaches here (JobCancelled → 已停止).
  // stopped_early now only means the time budget ran out — still a complete
  // (if truncated) search, so applying its best weights remains legitimate.
  h += `<div style="margin-top:10px;display:flex;gap:8px">
    <button class="btn btn-gn" onclick="applyTunerWeights()">应用最优权重到 config.json</button>
    <button class="btn btn-gy" onclick="renderHistory()">查看历史</button></div>`;
  document.getElementById('eval-result').innerHTML = h;
}

async function applyTunerWeights() {
  // Writing global weights with one click used to happen with no warning;
  // the game page can also overwrite them right back from its stale
  // in-memory config. The confirm + note make the blast radius visible.
  if (!confirm('把调参最优权重写入 config.json？\n新权重对之后创建的对局生效；对局页的「AI设置→应用」会用其内存配置覆盖本文件。')) return;
  // E.lastTunerRunId is captured by pollJob when the job finishes — the
  // panel's own run. Falling back to /tuner/best (the LATEST tuner run)
  // silently applied a different run's weights when the user reviewed an
  // older result.
  if (!E.lastTunerRunId) {
    try {
      const r = await fetch('/api/eval/tuner/best');
      const d = await r.json();
      E.lastTunerRunId = d.run && d.run.id;
    } catch (e) { /* ignore */ }
  }
  if (!E.lastTunerRunId) {
    document.getElementById('eval-result').insertAdjacentHTML('beforeend',
      '<div class="bad">没有可用的调参运行（先跑一次调参并等它入库）</div>');
    return;
  }
  const el = document.getElementById('eval-result');
  try {
    const r = await fetch('/api/eval/tuner/apply', { method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ run_id: E.lastTunerRunId }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.error) { el.insertAdjacentHTML('beforeend', '<div class="bad">应用失败: ' + escapeHtml(d.error || ('HTTP ' + r.status)) + '</div>'); return; }
    const rows = Object.entries(d.diff || {}).map(([k, v]) =>
      `<tr><td>${escapeHtml(k)}</td><td class="mono">${v.from}</td><td class="mono">${v.to}</td></tr>`).join('') || '<tr><td colspan="3">无变化</td></tr>';
    document.getElementById('eval-result').insertAdjacentHTML('beforeend',
      `<h3>已应用（diff）</h3><table class="ev"><tr><th>参数</th><th>原值</th><th>新值</th></tr>${rows}</table>`
      + `<div class="emp" style="padding:4px 0">${escapeHtml(d.note || '')}</div>`);
  } catch (e) {
    el.insertAdjacentHTML('beforeend', '<div class="bad">应用失败: ' + escapeHtml(e.message) + '</div>');
  }
}

async function postJob(url, body, el) {
  try {
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.error) {
      // A failed start must surface immediately — ignoring the status used
      // to leave job_id undefined and poll /jobs/undefined for ~22s.
      el.innerHTML = '<div class="bad">启动失败: ' + escapeHtml(d.error || ('HTTP ' + r.status)) + '</div>';
      return null;
    }
    return d;
  } catch (e) { el.innerHTML = '<div class="bad">错误: ' + escapeHtml(e.message) + '</div>'; return null; }
}

function startJob(jobId, renderFn) {
  if (!jobId) return;
  if (E.jobTimer) { clearTimeout(E.jobTimer); E.jobTimer = null; }
  if (E.jobId && E.jobId !== jobId && E.jobId !== 'pending') {
    // A previous job was still running — best-effort cancel it.
    fetch('/api/eval/jobs/' + E.jobId + '/cancel', { method: 'POST' }).catch(() => {});
  }
  E.jobId = jobId;
  E.jobStart = Date.now();
  E.jobRetries = 0;
  E.stopping = false;
  E.jobRenderFn = renderFn || null;
  renderParamPanel();       // show the stop button
  pollJob(jobId, renderFn);
}

function finishJob() {
  if (E.jobTimer) { clearTimeout(E.jobTimer); E.jobTimer = null; }
  E.jobId = null;
  E.jobStart = null;
  E.jobRetries = 0;
  E.stopping = false;
  E.jobRenderFn = null;
  renderParamPanel();       // hide the stop button
}

async function stopJob() {
  if (!E.jobId) return;
  if (E.jobTimer) { clearTimeout(E.jobTimer); E.jobTimer = null; }  // no double poll chains
  const jobId = E.jobId;
  const renderFn = E.jobRenderFn;
  E.stopping = true;
  try {
    await fetch('/api/eval/jobs/' + jobId + '/cancel', { method: 'POST' });
  } catch (e) { /* server may be slow; still mark stopping */ }
  const el = document.getElementById('eval-result');
  el.innerHTML = '<div class="running">正在停止…（当前局完成即中止）</div>';
  E.jobTimer = setTimeout(() => pollJob(jobId, renderFn), 1000);
}

async function pollJob(jobId, renderFn) {
  if (E.jobId !== jobId) return;   // stale poll — a newer job took over
  try {
    const r = await fetch('/api/eval/jobs/' + jobId);
    if (r.status === 404) {
      // Terminal: the job registry dropped it — retrying used to grind for
      // ~22s before a misleading "轮询错误: HTTP 404".
      document.getElementById('eval-result').innerHTML = '<div class="bad">任务不存在（服务器已重启或任务过期）</div>';
      finishJob();
      return;
    }
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    if (E.jobId !== jobId) return; // superseded while awaiting
    E.jobRetries = 0;              // reset on any successful poll
    if (E.stopping) {
      // User pressed 停止: keep the stopping notice visible until the
      // terminal poll lands instead of flashing progress bars over it.
      if (d.status === 'done') {
        if (d.run_id != null) E.lastTunerRunId = d.run_id;
        if (renderFn) renderFn(d.result);
        else document.getElementById('eval-result').innerHTML = '<div class="ok">任务已完成（结果已入历史）</div>';
        E.stopping = false;
        finishJob();
        return;
      }
      if (d.status === 'cancelled' || d.status === 'error') {
        document.getElementById('eval-result').innerHTML = d.status === 'cancelled'
          ? '<div style="color:#e67e22">已停止</div>'
          : '<div class="bad">错误: ' + escapeHtml(d.error) + '</div>';
        E.stopping = false;
        finishJob();
        return;
      }
      E.jobTimer = setTimeout(() => pollJob(jobId, renderFn), 800);
      return;
    }
    if (d.status === 'done') {
      // Remember which persisted run produced this panel — the tuner's
      // 应用最优权重 button must apply THIS run, not whatever /tuner/best
      // returns by the time the user clicks it.
      if (d.run_id != null) E.lastTunerRunId = d.run_id;
      if (renderFn) renderFn(d.result);
      else if (d.run_id == null) {
        // store_run failures are swallowed server-side; run_id null means
        // the result did NOT reach history — don't claim it did.
        document.getElementById('eval-result').innerHTML = '<div class="bad">任务已完成，但历史入库失败（结果仅存在于本页）</div>';
      } else {
        document.getElementById('eval-result').innerHTML = '<div class="ok">任务已完成（结果已入历史）</div>';
      }
      finishJob();
      return;
    }
    if (d.status === 'stalled') {
      // Heartbeat watchdog tripped: the job thread is wedged. Polling forever
      // showed a fake "运行中" — terminate the UI view and free the button.
      document.getElementById('eval-result').innerHTML =
        '<div class="bad">任务疑似停滞（心跳超时）— 可停止后重跑</div>';
      finishJob();
      return;
    }
    if (d.status === 'cancelled') {
      document.getElementById('eval-result').innerHTML = '<div style="color:#e67e22">已停止</div>';
      finishJob();
      return;
    }
    if (d.status === 'error') {
      document.getElementById('eval-result').innerHTML = '<div class="bad">错误: ' + escapeHtml(d.error) + '</div>';
      finishJob();
      return;
    }
    document.getElementById('eval-result').innerHTML = renderJobProgress(d);
    E.jobTimer = setTimeout(() => pollJob(jobId, renderFn), 500);
  } catch (e) {
    if (E.jobId !== jobId) return;
    // Transient failure (server restart, network blip) — retry before declaring death.
    E.jobRetries = (E.jobRetries || 0) + 1;
    if (E.jobRetries <= 5) {
      document.getElementById('eval-result').innerHTML = `<div class="running">轮询重试 ${E.jobRetries}/5…</div>`;
      E.jobTimer = setTimeout(() => pollJob(jobId, renderFn), 1500 * E.jobRetries);
    } else {
      document.getElementById('eval-result').innerHTML = '<div class="bad">轮询错误: ' + escapeHtml(e.message) + '</div>';
      finishJob();
    }
  }
}

// ------------------------------------------------------------------
// Live dashboard — mode-aware, reads job detail for rich graphics
// ------------------------------------------------------------------

const COMBO_CN = { SINGLE: '单张', PAIR: '对子', TRIPLE: '三条', TRIPLE_PAIR: '三带二',
  STRAIGHT: '顺子', CONSECUTIVE_PAIRS: '连对', CONSECUTIVE_TRIPLES: '钢板',
  NORMAL_BOMB: '炸弹', STRAIGHT_FLUSH: '同花顺', ROCKET: '天王炸' };

function renderJobProgress(d) {
  const det = d.detail || {};
  if (det.mode === 'multiprocess') return renderMpLive(d, det);
  if (det.phase) return renderTunerLive(d, det);
  if (det.game !== undefined && det.hand_sizes) return renderMatchLive(d, det);
  if (det.rr_pair) return renderRRLive(d, det);
  if (det.partial_summary) return renderBenchLive(d, det);
  if (det.solved !== undefined) return renderGenLive(d, det);
  // Generic fallback: bar + message + ETA
  const head = progressHead(d.progress, d.message, null);
  return `<div class="job-running">${head}</div>`;
}

function progressHead(p, msg, extra) {
  const pct = Math.round(Math.max(0, Math.min(1, p || 0)) * 100);
  const elapsed = E.jobStart ? fmtDuration((Date.now() - E.jobStart) / 1000) : '';
  const eta = computeEta(p);
  return `<div class="live-head">
    <span class="chip-run">运行中</span>
    <span class="big-pct">${pct}<small>%</small></span>
    <div class="pbar"><div class="pbar-fill" style="width:${pct}%"></div></div>
    <div class="job-eta">已运行 ${elapsed}${eta ? ' · 预计剩余 ' + eta : ''}</div>
    ${msg ? `<div class="job-msg">${escapeHtml(msg)}</div>` : ''}
    ${extra || ''}
  </div>`;
}

// Multiprocess match mode: live detail arrives once per completed game
// (move-level callbacks cannot cross process boundaries). Per-seed results
// stay identical to sequential mode; the per-move dashboard is the
// parallel=1 trade-off.
function renderMpLive(d, det) {
  const workers = det.workers || '?';
  const lastW = det.last_winner_team === 0 ? 'A 胜'
    : det.last_winner_team === 1 ? 'B 胜'
    : det.last_winner_team === -1 ? '出错' : '—';
  const stats = [
    ['并行进程', workers + ' 路'],
    ['完成局数', `${det.game || 0}/${det.n_games || '?'}`],
    ['最近结果', lastW],
    ['最近 seed', det.last_seed ?? '—'],
  ].map(([k, v]) => `<div class="stat-card"><div class="sc-k">${k}</div><div class="sc-v">${v}</div></div>`).join('');
  let scoreBlocks = '';
  if ((det.scores || []).length) {
    scoreBlocks = '<div class="score-row">' + det.scores.map(s =>
      `<div class="gblock ${s === 0 ? 'wA' : s === 1 ? 'wB' : s === -2 ? 'wRun' : 'wErr'}"></div>`).join('') + '</div>';
  }
  return `<div class="job-running">
    ${progressHead(d.progress,
      `多进程模式 · ${workers} 路并行 · 每局完成时更新`, scoreBlocks)}
    <div class="stat-row">${stats}</div>
    <div class="emp">多进程模式按局汇报进度（逐步明细请把并行设为 1）</div>
  </div>`;
}

function renderMatchLive(d, det) {
  const aName = (E.models[E.matchA] && (E.models[E.matchA].label || E.models[E.matchA].id)) || 'A';
  const bName = (E.models[E.matchB] && (E.models[E.matchB].label || E.models[E.matchB].id)) || 'B';
  const maxHand = 27;
  const seats = [0, 1, 2, 3].map(p => {
    const n = det.hand_sizes[p] || 0;
    const teamCls = p % 2 === 0 ? 'tA' : 'tB';
    const nm = p % 2 === 0 ? aName : bName;
    return `<div class="seat-bar"><span class="seat-lb">P${p + 1} ${nm}</span>
      <div class="seat-track"><div class="seat-fill ${teamCls}" style="width:${Math.round(n / maxHand * 100)}%"></div></div>
      <span class="seat-n">${n}</span></div>`;
  }).join('');
  // Sparkline: recent move durations
  const hist = det.move_ms_hist || [];
  const hMax = Math.max(50, ...hist);
  const spark = hist.map(ms =>
    `<div class="spark-col${ms > 1000 ? ' slow' : ''}" style="height:${Math.max(2, Math.round(ms / hMax * 40))}px" title="${ms}ms"></div>`
  ).join('');
  const thinkTotal = Math.max(1, (det.think_ms || [0, 0]).reduce((a, b) => a + b, 0));
  const tA = (det.think_ms ? det.think_ms[0] : 0), tB = (det.think_ms ? det.think_ms[1] : 0);
  const pctA = Math.round(tA / thinkTotal * 100);
  const lastAct = det.last_action === 'pass'
    ? `P${(det.last_player ?? -1) + 1} 过牌`
    : `P${(det.last_player ?? -1) + 1} 出 ${escapeHtml(COMBO_CN[det.last_combo_type] || det.last_combo_type || '?')} <span class="mono">${escapeHtml((det.last_combo_cards || []).join(' '))}</span>`;
  const stats = [
    ['当前局', `${det.game}/${det.n_games}`],
    ['第几步', det.move],
    ['轮次', det.trick],
    ['步速', (det.moves_per_sec || 0).toFixed(2) + '/s'],
    ['上一步', Math.round(det.last_move_ms || 0) + 'ms'],
    ['平均步', Math.round(det.avg_move_ms || 0) + 'ms'],
  ].map(([k, v]) => `<div class="stat-card"><div class="sc-k">${k}</div><div class="sc-v">${v}</div></div>`).join('');
  let scoreBlocks = '';
  if ((det.scores || []).length) {
    scoreBlocks = '<div class="score-row">' + det.scores.map(s =>
      `<div class="gblock ${s === 0 ? 'wA' : s === 1 ? 'wB' : s === -2 ? 'wRun' : 'wErr'}"></div>`).join('') + '</div>';
  }
  return `<div class="job-running">
    ${progressHead(d.progress,
      `局 ${det.game}/${det.n_games} · 第 ${det.move} 步 · 最新：${lastAct}`, scoreBlocks)}
    <div class="stat-row">${stats}</div>
    <h3>手牌余量</h3>${seats}
    <h3>思考时间（速度去哪了）</h3>
    <div class="duel-bar">
      <div class="duel-a" style="width:${pctA}%">${aName} ${fmtMs(tA)}</div>
      <div class="duel-b" style="flex:1">${bName} ${fmtMs(tB)}</div>
    </div>
    <h3>最近 ${MAX_SPARK} 步耗时</h3>
    <div class="spark">${spark || '<span class="emp">采样中…</span>'}</div>
  </div>`;
}

function renderRRLive(d, det) {
  // The sub-match detail (game/hand_sizes/...) renders as the "current match"
  // panel; hide its own progress header since the RR header already has one.
  const inner = det.hand_sizes
    ? renderMatchLive({ progress: d.progress }, det).replace(/^[\s\S]*?<div class="stat-row">/, '<div class="stat-row">')
    : '';
  const rank = (det.elo || []).map((e, i) =>
    `<tr><td>${i + 1}</td><td>${escapeHtml(e.label)}</td><td>${e.rating}</td></tr>`).join('');
  return `<div class="job-running">
    ${progressHead(d.progress, `对局 ${det.rr_done + 1}/${det.rr_total} · ${escapeHtml(det.rr_pair)}`)}
    <h3>当前对阵</h3>${inner || '<div class="emp">等待首局…</div>'}
    <h3>实时 Elo</h3><table class="ev"><tr><th>#</th><th>模型</th><th>Elo</th></tr>${rank}</table>
  </div>`;
}

function renderBenchLive(d, det) {
  const sum = det.partial_summary || [];
  const board = sum.length
    ? '<table class="ev"><tr><th>模型</th><th>准确率</th><th>正确/总数</th><th>平均</th></tr>'
      + sum.map(s => `<tr><td>${escapeHtml(s.model_name)}</td>
        <td class="${s.accuracy >= 80 ? 'ok' : s.accuracy >= 50 ? '' : 'bad'}">${s.accuracy}%${s.wilson ? ` <span class="mono">[${s.wilson[0]}–${s.wilson[1]}]</span>` : ''}</td>
        <td>${s.correct}/${s.total}</td><td>${s.avg_ms}ms</td></tr>`).join('') + '</table>'
    : '<div class="emp">等待首个场景完成…</div>';
  // Matrix cells light up as results land
  const matrix = (det.matrix || []).map(cell => {
    const [ok, err] = cell;
    const cls = err ? 'mx-err' : ok ? 'mx-ok' : 'mx-bad';
    const ch = err ? '!' : ok ? '✓' : '✗';
    return `<div class="mx-cell ${cls}">${ch}</div>`;
  }).join('');
  return `<div class="job-running">
    ${progressHead(d.progress,
      `场景 ${det.si}/${det.n_scenarios} · ${escapeHtml(det.scenario_name || '')} · 模型 ${det.mi}/${det.n_models} · ${escapeHtml(det.model_name || '')}`,
      `<div class="bench-last">上一判定：<span class="${det.last_correct ? 'ok' : 'bad'}">${det.last_correct ? '正确 ✓' : '错误 ✗'}</span> · ${Math.round(det.last_ms || 0)}ms</div>`)}
    <h3>实时排行榜</h3>${board}
    <h3>逐格点亮</h3><div class="mx-grid">${matrix}</div>
  </div>`;
}

function renderGenLive(d, det) {
  const total = (det.solved || 0) + (det.skipped || 0);
  const solvedPct = total ? Math.round((det.solved / total) * 100) : 0;
  return `<div class="job-running">
    ${progressHead(d.progress, `已生成 ${det.solved}/${det.of_n}（跳过 ${det.skipped}）`)}
    <div class="dual-bar">
      <div class="dual-solved" style="width:${solvedPct}%">求解成功 ${det.solved}</div>
      <div class="dual-skipped" style="flex:1">跳过 ${det.skipped}</div>
    </div>
    <div class="job-eta">共尝试 ${det.attempts || 0} 次 · 精确解标注较慢，属正常现象</div>
  </div>`;
}

const MAX_SPARK = 60;

function fmtMs(ms) {
  if (ms >= 60000) return Math.floor(ms / 60000) + 'm' + Math.round((ms % 60000) / 1000) + 's';
  if (ms >= 1000) return (ms / 1000).toFixed(1) + 's';
  return Math.round(ms) + 'ms';
}

function computeEta(p) {
  if (!E.jobStart || p <= 0) return '…';
  const elapsed = (Date.now() - E.jobStart) / 1000;
  const remaining = elapsed / p - elapsed;
  if (remaining < 0) return '即将完成';
  return fmtDuration(remaining);
}

function fmtDuration(s) {
  if (s < 60) return Math.round(s) + 's';
  return Math.floor(s / 60) + 'm ' + Math.round(s % 60) + 's';
}

function renderMatch(m) {
  const n = m.n_games, aw = m.a_wins, bw = m.b_wins;
  const aName = (m.a && (m.a.label || m.a.id)) || 'A';
  const bName = (m.b && (m.b.label || m.b.id)) || 'B';
  let h = `<h3>自对弈结果</h3><div>${escapeHtml(aName)} ${aw} : ${bw} ${escapeHtml(bName)}（${n} 局，${m.elapsed_s}s）</div>`;
  h += '<div style="color:#888;font-size:0.78em">真实参数：' + escapeHtml(JSON.stringify({ a: m.a, b: m.b, n_games: n })) + '</div>';
  for (const g of (m.games || [])) for (const a of (g.llm || [])) {
    h += `<p>种子 ${g.seed} / P${a.player_id} · ${escapeHtml(a.config.provider)} / ${escapeHtml(a.calls.map(c=>c.model).filter((v,i,s)=>s.indexOf(v)===i).join(', '))} · 真实LLM ${a.success} · 缓存 ${a.cache_hits} · 回退 ${a.fallback} · 失败 ${a.failures} · ${a.usage.total_tokens} tokens · 费用未知</p>`;
    h += `<details><summary>逐决策延迟与归属</summary>${a.decisions.map(d=>`<p>${escapeHtml(d.decision_id)} · ${d.elapsed_ms}ms</p>${LLMUI.metrics(d)}`).join('')}</details>`;
  }
  h += '<table class="ev"><tr><th>#</th><th>种子</th><th>胜方</th><th>局数</th></tr>' +
    (m.games || []).map((g, i) => `<tr><td>${i + 1}</td><td>${g.seed}</td><td>${g.winning_team === 0 ? escapeHtml(aName) : g.winning_team === 1 ? escapeHtml(bName) : '<span style="color:#e67e22">出错</span>'}</td><td>${g.rounds_played}</td></tr>`).join('') + '</table>';
  document.getElementById('eval-result').innerHTML = h;
}

function renderRoundRobin(d) {
  const rk = d.ranking || [];
  let h = '<h3>Elo 排名</h3><table class="ev"><tr><th>排名</th><th>模型</th><th>Elo</th><th>胜/负</th></tr>' +
    rk.map((r, i) => `<tr><td>${i + 1}</td><td>${escapeHtml((r.model && (r.model.label || r.model.id)) || '?')}</td><td>${r.rating}</td><td>${r.wins}/${r.losses}</td></tr>`).join('') + '</table>';
  document.getElementById('eval-result').innerHTML = h;
}

function renderGenerate(d) {
  let h = `<h3>生成完成</h3><div>新增 ${d.generated} 条场景</div>`;
  h += '<table class="ev"><tr><th>ID</th><th>名称</th><th>手牌</th><th>期望</th></tr>' +
    (d.scenarios || []).map(s => `<tr><td>${escapeHtml(s.id)}</td><td>${escapeHtml(s.name)}</td><td>${s.hand_size}张</td><td>${s.expected_pass ? '过牌' : '出牌'}</td></tr>`).join('') + '</table>';
  document.getElementById('eval-result').innerHTML = h;
  init(); // refresh counts
}

// ==================================================================
// History — persisted runs (SQLite store), Elo trend, A/B compare
// ==================================================================

const HIST_COLORS = ['#4e8cff', '#e67e22', '#27ae60', '#9b59b6', '#e74c3c', '#16a085'];

async function renderHistory() {
  const el = document.getElementById('eval-result');
  el.innerHTML = '<div class="emp">加载历史…</div>';
  let runs = [];
  try {
    const r = await fetch('/api/eval/history?limit=100');
    const d = await r.json();
    runs = d.runs || [];
  } catch (e) {
    el.innerHTML = '<div class="bad">加载失败: ' + escapeHtml(e.message) + '</div>';
    return;
  }
  if (!runs.length) {
    el.innerHTML = '<div class="emp">暂无历史记录 — 跑一次基准 / 自对弈后会自动入库</div>';
    return;
  }
  const ids = runs.map(r => r.id);
  const opts = ids.map((id, i) => `<option value="${id}">#${id}</option>`).join('');
  let h = '<h3>回归基线</h3><div id="reg-section">加载中…</div>';
  h += '<h3>Elo 走势（循环赛）</h3>' + renderEloTrend(runs);
  h += '<h3>A / B 对比</h3><div style="display:flex;gap:8px;align-items:center">' +
    `<select id="hist-cmp-a" onchange="renderHistCompare()">${opts}</select>` +
    '<span>vs</span>' +
    `<select id="hist-cmp-b" onchange="renderHistCompare()">${ids.map((id, i) => `<option value="${id}"${i === 1 ? ' selected' : ''}>#${id}</option>`).join('')}</select>` +
    '</div><div id="hist-compare"></div>';
  h += '<h3>全部记录</h3><table class="ev"><tr><th>#</th><th>时间(UTC)</th><th>类型</th><th>关键指标</th><th>git</th><th></th></tr>' +
    runs.map(r => `<tr class="hrow" onclick="renderRunDetail(${r.id})">
      <td>${r.id}</td><td>${escapeHtml(r.ts_utc || '')}</td>
      <td><span class="chip-kind k-${escapeHtml(r.kind)}">${escapeHtml(r.kind)}</span></td>
      <td>${escapeHtml(histMetricPreview(r))}</td>
      <td class="mono">${escapeHtml(r.git_commit || '-')}</td>
      <td><a href="/api/eval/export/${r.id}?format=html" target="_blank" onclick="event.stopPropagation()">报告</a></td>
    </tr>`).join('') + '</table>';
  el.innerHTML = h;
  renderHistCompare();
  loadRegressionSection();
}

// ---- Regression baseline (stage 3.5) ----

async function loadRegressionSection() {
  const box = document.getElementById('reg-section');
  if (!box) return;
  try {
    const r = await fetch('/api/eval/regression/latest');
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    if (!d.run) {
      box.innerHTML = '<div class="emp">尚无回归记录 — <button class="btn btn-gn" onclick="runRegression()">运行回归套件</button></div>';
      return;
    }
    const verdict = d.verdict || 'unknown';
    const badge = verdict === 'green' ? '<span class="badge badge-green">回归通过 ✓</span>'
      : verdict === 'red' ? '<span class="badge badge-red">回归异常 ✗</span>'
      : verdict === 'no-baseline' ? '<span class="badge badge-gray">无基线</span>'
      : verdict === 'no-comparable-metrics' ? '<span class="badge badge-gray">无可比指标</span>'
      : `<span class="badge badge-gray">${escapeHtml(verdict)}</span>`;
    const baseNote = d.baseline_run_id
      ? `<span class="mono" style="color:#888">当前基线 #${d.baseline_run_id}</span>` : '';
    box.innerHTML = `<div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
      ${badge}
      <span class="mono">#${d.run.id} · ${escapeHtml(d.run.ts_utc || '')}</span>
      ${baseNote}
      <button class="btn btn-gn" onclick="runRegression()">重跑</button>
      <button class="btn btn-gy" onclick="saveRegressionBaseline(${d.run.id})">存为基线</button>
      <a class="btn btn-gy" href="/api/eval/export/${d.run.id}?format=html" target="_blank">报告</a>
    </div>`;
  } catch (e) {
    box.innerHTML = '<div class="bad">回归状态加载失败</div>';
  }
}

function runRegression() {
  const el = document.getElementById('eval-result');
  // Same job-lock discipline as the other run* entry points: the regression
  // section buttons aren't covered by the run-panel's disabled state, so a
  // click during a running tuner/match used to cancel that job mid-flight.
  if (E.jobId) { el.innerHTML = '<div class="bad">有任务正在运行，请先停止或等待完成</div>'; return; }
  if (!_lockJobId()) return;
  el.innerHTML = '<div class="running">启动回归套件（基准 + 固定 seed 自对弈）…</div>';
  postJob('/api/eval/regression', {}, el)
    .then(d => {
      if (d && d.job_id) startJob(d.job_id, renderRegressionResult);
      else _unlockJobId();   // start failed — release the optimistic lock
    });
}

function renderRegressionResult(res) {
  const verdict = res.verdict || 'unknown';
  const badge = verdict === 'green' ? '<span class="badge badge-green">回归通过 ✓</span>'
    : verdict === 'red' ? '<span class="badge badge-red">回归异常 ✗</span>'
    : verdict === 'no-baseline' ? '<span class="badge badge-gray">无基线 — 尚未保存任何基线，先「存为基线」</span>'
    : verdict === 'no-comparable-metrics' ? '<span class="badge badge-gray">无可比指标 — 基线与当前模型键不匹配，不能算通过</span>'
    : `<span class="badge badge-gray">${escapeHtml(verdict)}</span>`;
  const breaches = (res.compare && res.compare.breaches) || [];
  let h = `<h3>回归结果</h3><div>${badge} <span class="mono">对比基线 #${res.baseline_run_id ?? '-'}</span></div>`;
  if (breaches.length) {
    h += '<table class="ev"><tr><th>指标</th><th>当前</th><th>基线</th><th>偏差(pp)</th><th>容差</th></tr>' +
      breaches.map(b => `<tr><td>${escapeHtml(b.metric)}</td><td>${b.current}</td><td>${b.baseline}</td>` +
        `<td class="bad">${b.delta_pp > 0 ? '+' : ''}${b.delta_pp}</td><td>±${b.tolerance_pp}</td></tr>`).join('') + '</table>';
  }
  const bench = (res.metrics && res.metrics.benchmark) || {};
  h += '<h4>基准指标</h4><table class="ev"><tr><th>模型</th><th>准确率</th></tr>' +
    Object.entries(bench).map(([m, v]) => `<tr><td>${escapeHtml(m)}</td><td>${v.accuracy}%${v.wilson ? ` <span class="mono">[${v.wilson[0]}–${v.wilson[1]}]</span>` : ''}</td></tr>`).join('') + '</table>';
  const ms = (res.metrics && res.metrics.match) || {};
  h += `<h4>自对弈</h4><div class="mono">A ${ms.a_share ?? '-'}% : ${ms.b_share ?? '-'}% B（${ms.n_games ?? 0} 局）</div>`;
  h += `<div style="margin-top:10px"><button class="btn btn-gy" onclick="renderHistory()">← 返回历史</button>` +
    `<button class="btn btn-gn" onclick="saveRegressionBaseline(null)">存为基线</button></div>`;
  document.getElementById('eval-result').innerHTML = h;
}

async function saveRegressionBaseline(runId) {
  if (!runId) {
    // latest regression run
    try {
      const r = await fetch('/api/eval/regression/latest');
      const d = await r.json();
      runId = d.run && d.run.id;
    } catch (e) { /* fallthrough */ }
  }
  if (!runId) return;
  try {
    const r = await fetch('/api/eval/regression/baseline', { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ run_id: runId }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || d.error) {
      const el = document.getElementById('eval-result');
      if (el) el.insertAdjacentHTML('beforeend', '<div class="bad">保存基线失败: ' + escapeHtml(d.error || ('HTTP ' + r.status)) + '</div>');
    }
  } catch (e) { /* network error — section reload will show the old state */ }
  loadRegressionSection();
}

function histMetricPreview(r) {
  const s = r.summary || {};
  if (r.kind === 'benchmark') {
    const sum = s.summary || [];
    return sum.map(x => `${x.model_name || x.model} ${x.accuracy}%`).join(' · ') || '-';
  }
  if (r.kind === 'match') {
    return `A ${s.a_wins} : ${s.b_wins} B (${s.n_games} 局)`;
  }
  if (r.kind === 'round_robin') {
    const rk = s.ranking || [];
    return rk.map(x => `${(x.model && (x.model.label || x.model.id)) || '?'} ${x.rating}`).join(' · ') || '-';
  }
  if (r.kind === 'regression') return s.verdict ? ('回归: ' + s.verdict) : '-';
  if (r.kind === 'generate') return `生成 ${s.generated ?? '?'} 条场景`;
  return Object.keys(s).slice(0, 3).map(k => `${k}=${JSON.stringify(s[k]).slice(0, 30)}`).join(' · ') || '-';
}

function renderEloTrend(runs) {
  // Chronological round_robin runs; one polyline per model (by model_id).
  const rr = runs.filter(r => r.kind === 'round_robin' && r.rules_era === 'current').slice().reverse();
  const byModel = {};
  rr.forEach(r => (r.models || []).forEach(m => {
    if (m.elo == null) return;
    (byModel[m.model_id] = byModel[m.model_id] || []).push(m.elo);
  }));
  const modelIds = Object.keys(byModel);
  if (rr.length < 2 || !modelIds.length) {
    return '<div class="emp">仅当前规则：至少两次循环赛后显示 Elo 走势；旧规则和未知结果不接入此曲线。</div>';
  }
  const W = 640, H = 160, PAD = 28;
  const all = modelIds.flatMap(k => byModel[k]);
  const minY = Math.min(...all) - 5, maxY = Math.max(...all) + 5;
  const xAt = i => PAD + i * ((W - 2 * PAD) / Math.max(1, rr.length - 1));
  const yAt = v => H - PAD - (v - minY) * ((H - 2 * PAD) / (maxY - minY));
  let svg = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W}px;background:#fafbff;border:1px solid #e5e8f0;border-radius:8px">`;
  for (let g = 0; g <= 2; g++) {
    const gy = PAD + g * ((H - 2 * PAD) / 2);
    const gv = Math.round(maxY - g * (maxY - minY) / 2);
    svg += `<line x1="${PAD}" y1="${gy}" x2="${W - PAD}" y2="${gy}" stroke="#e5e8f0"/>` +
      `<text x="2" y="${gy + 4}" font-size="10" fill="#889">${gv}</text>`;
  }
  modelIds.forEach((k, ki) => {
    const pts = byModel[k].map((v, i) => `${xAt(i)},${yAt(v)}`).join(' ');
    const color = HIST_COLORS[ki % HIST_COLORS.length];
    svg += `<polyline points="${pts}" fill="none" stroke="${color}" stroke-width="2"/>`;
    svg += `<text x="${W - PAD - 40}" y="${14 + ki * 13}" font-size="11" fill="${color}">${escapeHtml(String(k))}</text>`;
  });
  svg += '</svg>';
  return svg;
}

async function renderHistCompare() {
  const aId = document.getElementById('hist-cmp-a')?.value;
  const bId = document.getElementById('hist-cmp-b')?.value;
  const box = document.getElementById('hist-compare');
  if (!aId || !bId || !box) return;
  // Sequence guard: flipping A then B quickly used to let the slower
  // (earlier) response overwrite the newer one.
  const seq = (E.cmpSeq = (E.cmpSeq || 0) + 1);
  try {
    const [ra, rb] = await Promise.all([
      fetch('/api/eval/history/' + aId),
      fetch('/api/eval/history/' + bId),
    ]);
    if (!ra.ok || !rb.ok) throw new Error('HTTP ' + (!ra.ok ? ra.status : rb.status));
    if (seq !== E.cmpSeq) return;
    const a = await ra.json(), b = await rb.json();
    box.innerHTML = compareTable(a, b);
  } catch (e) {
    if (seq !== E.cmpSeq) return;
    box.innerHTML = '<div class="bad">对比加载失败: ' + escapeHtml(e.message) + '</div>';
  }
}

function compareTable(a, b) {
  const rows = [];
  // Skip params that are missing on BOTH sides (all-empty rows carry no info)
  const paramRows = [...new Set([...Object.keys(a.params || {}), ...Object.keys(b.params || {})])]
    .filter(k => k !== 'models' &&
      ((a.params || {})[k] !== undefined || (b.params || {})[k] !== undefined) &&
      !((a.params || {})[k] === undefined && (b.params || {})[k] === undefined) &&
      !(((a.params || {})[k] == null) && ((b.params || {})[k] == null)));
  if (paramRows.length) {
    rows.push('<tr><th colspan="3">参数</th></tr>');
    rows.push(paramRows.map(k =>
      `<tr><td>${escapeHtml(k)}</td><td class="mono">${escapeHtml(JSON.stringify((a.params || {})[k]) ?? '')}</td>` +
      `<td class="mono">${escapeHtml(JSON.stringify((b.params || {})[k]) ?? '')}</td></tr>`).join(''));
  }
  rows.push('<tr><th colspan="3">指标</th></tr>');
  rows.push(`<tr><td>类型</td><td>${escapeHtml(a.kind || '')}</td><td>${escapeHtml(b.kind || '')}</td></tr>`);
  rows.push(`<tr><td>时间(UTC)</td><td>${escapeHtml(a.ts_utc || '')}</td><td>${escapeHtml(b.ts_utc || '')}</td></tr>`);
  const am = a.models || [], bm = b.models || [];
  const maxLen = Math.max(am.length, bm.length);
  for (let i = 0; i < maxLen; i++) {
    const x = am[i] || {}, y = bm[i] || {};
    rows.push(`<tr><td>模型${i + 1}</td>` +
      `<td>${escapeHtml(String(x.model_id || '-'))} acc ${x.accuracy ?? '-'} elo ${x.elo ?? '-'} 胜负 ${x.wins ?? '-'}/${x.losses ?? '-'}</td>` +
      `<td>${escapeHtml(String(y.model_id || '-'))} acc ${y.accuracy ?? '-'} elo ${y.elo ?? '-'} 胜负 ${y.wins ?? '-'}/${y.losses ?? '-'}</td></tr>`);
  }
  return `<table class="ev"><tr><th>项</th><th>#${a.id}</th><th>#${b.id}</th></tr>${rows.join('')}</table>`;
}

async function renderRunDetail(id) {
  const el = document.getElementById('eval-result');
  el.innerHTML = '<div class="emp">加载详情…</div>';
  try {
    const r = await fetch('/api/eval/history/' + id);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const run = await r.json();
    let h = `<div><button class="btn btn-gy" onclick="renderHistory()">← 返回列表</button></div>`;
    h += `<h3>#${run.id} · ${escapeHtml(run.kind)} · ${escapeHtml(run.ts_utc || '')}</h3>`;
    h += `<div class="mono" style="font-size:0.78em;color:#666">git ${escapeHtml(run.git_commit || '-')} · seed ${run.seed ?? '-'} · notes ${escapeHtml(run.notes || '-')}</div>`;
    h += '<h4>参数</h4><pre class="mono" style="font-size:0.75em;white-space:pre-wrap">' + escapeHtml(JSON.stringify(run.params, null, 2)) + '</pre>';
    h += '<h4>结果摘要</h4><pre class="mono" style="font-size:0.75em;white-space:pre-wrap">' + escapeHtml(JSON.stringify(run.summary, null, 2)) + '</pre>';
    if ((run.models || []).length) {
      h += '<h4>模型明细</h4><table class="ev"><tr><th>模型</th><th>准确率</th><th>Elo</th><th>胜/负</th><th>平均</th></tr>' +
        run.models.map(m => `<tr><td>${escapeHtml(String(m.model_name || m.model_id))}</td>` +
          `<td>${m.accuracy != null ? m.accuracy + '%' : '-'}</td><td>${m.elo != null ? m.elo : '-'}</td>` +
          `<td>${m.wins != null ? (m.wins + '/' + m.losses) : '-'}</td><td>${m.avg_ms != null ? m.avg_ms + 'ms' : '-'}</td></tr>`).join('') + '</table>';
    }
    h += '<h4>导出</h4><div style="display:flex;gap:8px">' +
      `<a class="btn btn-gy" href="/api/eval/export/${run.id}?format=json" target="_blank">JSON</a>` +
      `<a class="btn btn-gy" href="/api/eval/export/${run.id}?format=csv" target="_blank">CSV</a>` +
      `<a class="btn btn-gy" href="/api/eval/export/${run.id}?format=html" target="_blank">HTML 报告</a></div>`;
    el.innerHTML = h;
  } catch (e) {
    el.innerHTML = '<div class="bad">加载失败: ' + escapeHtml(e.message) + '</div>';
  }
}

// ==================================================================
// Benchmark charts — 模型梯队 / 对阵战绩 / 时间线（纯 DOM + SVG，无依赖）
// 数据来自 GET /api/eval/benchmark/summary（历史库的只读聚合）
// ==================================================================

const CHART_W = 660;

// External reference points — PUBLISHED numbers, not measured here.
// Source: DanLM README (github.com/dashidhy/DanLM), read 2026-10-14; the
// metric is their "random single-round win rate" (1000 rounds, seed=42), which
// is NOT identical to this project's panel win rate (level-change bookkeeping
// and tribute details differ). They are shown side by side as an order-of-
// magnitude yardstick only, never as a like-for-like delta.
const EXTERNAL_REFS = {
  source: 'DanLM README（github.com/dashidhy/DanLM，2026-10-14 读取）',
  metric: '单轮胜率（1000 局 seed=42）',
  rows: [
    { bot: 'njupt-guandan-ai', pat: /njupt/i, vals: { DanZero: 0.714, 'DanZero V1T': 0.778, 'DanLM V1': 0.819 } },
    { bot: 'chick-squad', pat: /chick/i, vals: { DanZero: 0.746, 'DanZero V1T': 0.808, 'DanLM V1': 0.821 } },
    { bot: 'guanglan-iot', pat: /guanglan/i, vals: { DanZero: 0.773, 'DanZero V1T': 0.818, 'DanLM V1': 0.809 } },
    { bot: 'egg-expert', pat: /egg-expert|expert/i, vals: { DanZero: 0.788, 'DanZero V1T': 0.832, 'DanLM V1': 0.823 } },
    { bot: 'egg-pancake', pat: /pancake/i, vals: { DanZero: 0.791, 'DanZero V1T': 0.859, 'DanLM V1': 0.859 } },
  ],
  notes: [
    'Botzone 掼蛋天梯 Elo：miai 1300.44 · DanLM 1178.45 · FableDan 1143.46（另一口径）。',
    '对人类校准（论文数据）：GS2 42.5% · SDMC 39.6% · DanZero 34.3% —— 公开最强也**未过半**。',
  ],
};

// Our best measured win rate against each external bot, read off the same
// matchup rows the table above uses. When the bot is side A the row's rate is
// the bot's, so ours is its complement.
function ourBestVs(pat, matchups) {
  let best = null, model = '';
  for (const m of matchups) {
    const aIsBot = pat.test(m.a || ''), bIsBot = pat.test(m.b || '');
    if (!aIsBot && !bIsBot) continue;
    const ours = aIsBot
      ? (m.a_win_rate == null ? null : 1 - m.a_win_rate)
      : m.a_win_rate;
    if (ours == null) continue;
    if (best == null || ours > best) { best = ours; model = aIsBot ? m.b : m.a; }
  }
  return { rate: best, model };
}

function externalRefsPanel(matchups) {
  const E = EXTERNAL_REFS;
  const models = ['DanZero', 'DanZero V1T', 'DanLM V1'];
  let h = '<table class="ev"><tr><th>外部 bot</th>'
    + models.map(m => `<th>${m}</th>`).join('')
    + '<th>本机最好实测</th><th>量级差</th></tr>';
  for (const row of E.rows) {
    const ours = ourBestVs(row.pat, matchups);
    const top = Math.max(...models.map(m => row.vals[m]));
    h += `<tr><td>${escapeHtml(row.bot)}</td>`
      + models.map(m => `<td class="mono">${pctTxt(row.vals[m])}</td>`).join('')
      + `<td class="mono">${ours.rate == null ? '-' : pctTxt(ours.rate) + (ours.model ? ' <span style="color:#888">(' + escapeHtml(ours.model) + ')</span>' : '')}</td>`
      + `<td class="mono bad">${ours.rate == null ? '-' : '−' + ((top - ours.rate) * 100).toFixed(0) + 'pp'}</td></tr>`;
  }
  h += '</table>';
  h += `<div class="chart-note">外部列 = <b>公开数据</b>（${escapeHtml(E.metric)} · 出处：${escapeHtml(E.source)}）`;
  h += '；本机列 = 本仓库面板实测（口径与公开数据<b>不同</b>，仅供量级对照）。';
  for (const n of E.notes) h += '<br>' + n;
  h += '</div>';
  return h;
}

async function renderBenchmarkCharts(era = "current") {
  const el = document.getElementById('eval-result');
  if (!el) return;
  el.innerHTML = '<div class="emp">加载基准图表…</div>';
  let d;
  try {
    const r = await fetch('/api/eval/benchmark/summary?limit=200&era=' + encodeURIComponent(era));
    if (!r.ok) throw new Error('HTTP ' + r.status);
    d = await r.json();
  } catch (e) {
    el.innerHTML = '<div class="bad">加载失败: ' + escapeHtml(e.message) + '</div>';
    return;
  }
  el.innerHTML = chartPanel(d);
}

function pctTxt(p, digits) {
  return (p == null) ? '-' : (p * 100).toFixed(digits == null ? 1 : digits) + '%';
}

function chartPanel(d) {
  const ladder = d.ladder || [], matchups = d.matchups || [], timeline = d.timeline || [];
  const unk = d.unknown || {};
  let h = `<div class="chart-head">
    <h3>基准图表</h3>
    <span class="mono chart-meta">扫描 ${d.runs_scanned || 0} 条运行 · 生成于 ${escapeHtml(d.generated_at || '')}</span>
    <button class="btn btn-gy" onclick="renderBenchmarkCharts()" title="重新拉取 /api/eval/benchmark/summary">↻ 刷新</button>
  </div>`;
  h += '<label>规则版本 <select onchange="renderBenchmarkCharts(this.value)">' +
    Object.keys({current:0, ...d.available_eras}).map(e => `<option value="${escapeHtml(e)}" ${e === d.rules_era ? 'selected' : ''}>${escapeHtml(e)} (${(d.available_eras || {})[e] || 0})</option>`).join('') + '</select></label>';
  h += `<p class="chart-meta">${escapeHtml(d.rules_era_note || '')}</p>`;
  // Bad rows are reported instead of silently disappearing from the charts.
  if ((unk.total || 0) > 0) {
    const samples = (unk.samples || []).map(s => '#' + s.run_id + ' ' + s.reason).join('；');
    h += `<div class="chart-warn">${unk.total} 行无法解析（运行 ${unk.runs || 0} · 对阵 ${unk.match_rows || 0} · 模型 ${unk.model_rows || 0}）`
      + (samples ? '：' + escapeHtml(samples) : '') + '</div>';
  }
  if (!ladder.length && !matchups.length && !timeline.length) {
    h += '<div class="emp">暂无历史数据 — 先跑一次基准 / 自对弈，结果自动入库后即可成图</div>';
    return h;
  }
  h += '<h3>模型梯队（胜率 · Wilson 95% 置信区间）</h3>' + ladderChart(ladder);
  h += '<h3>对阵战绩（比分 A-B）</h3>' + matchupTable(matchups);
  h += '<h3>外部参照（公开 SOTA vs 本机实测）</h3>' + externalRefsPanel(matchups);
  h += '<h3>时间线（每次运行的最好胜率）</h3>' + timelineChart(timeline);
  return h;
}

// Horizontal bars: win rate per model with a Wilson CI whisker. The bar's
// <title> carries wins/losses/CI/accuracy so no extra table is needed.
function ladderChart(rows) {
  if (!rows.length) return '<div class="emp">暂无胜率数据（需要自对弈 / 循环赛历史）</div>';
  const W = CHART_W, LAB = 130, ROW = 26, TOP = 10, BOT = 18;
  const H = TOP + rows.length * ROW + BOT;
  const x0 = LAB, x1 = W - 58;
  const xAt = p => x0 + Math.max(0, Math.min(1, p)) * (x1 - x0);
  let svg = `<svg viewBox="0 0 ${W} ${H}" class="chart-svg" style="max-width:${W}px" role="img">`;
  for (let g = 0; g <= 4; g++) {
    const gx = xAt(g / 4);
    svg += `<line x1="${gx}" y1="${TOP}" x2="${gx}" y2="${H - BOT}" stroke="#2a2d33"/>`
      + `<text x="${gx}" y="${H - 5}" font-size="9" fill="#778899" text-anchor="middle">${g * 25}%</text>`;
  }
  rows.forEach((m, i) => {
    const cy = TOP + i * ROW + ROW / 2 - 3;
    const wr = m.win_rate;
    const tip = `${m.label}：${m.wins}胜${m.losses}负（${m.total} 局）`
      + (wr == null ? ' · 无对局' : ` · 胜率 ${pctTxt(wr)}`)
      + (m.ci_low == null ? '' : ` · CI [${pctTxt(m.ci_low)}–${pctTxt(m.ci_high)}]`)
      + (m.accuracy == null ? '' : ` · 场景准确率 ${m.accuracy}%（${m.accuracy_samples || 0} 样本）`);
    svg += `<text x="4" y="${cy + 4}" font-size="11" fill="#dddddd">${escapeHtml(m.label)}</text>`
      + `<rect x="${x0}" y="${cy - 6}" width="${x1 - x0}" height="12" rx="3" fill="#1d2026"/>`;
    if (wr == null) {
      svg += `<text x="${x0 + 6}" y="${cy + 4}" font-size="10" fill="#777777">无对局（仅基准准确率）</text>`;
    } else {
      const bw = Math.max(2, xAt(wr) - x0);
      svg += `<rect x="${x0}" y="${cy - 6}" width="${bw}" height="12" rx="3" `
        + `fill="${wr >= 0.5 ? '#27ae60' : '#c0392b'}" fill-opacity="0.85"><title>${escapeHtml(tip)}</title></rect>`;
      if (m.ci_low != null && m.ci_high != null) {
        const cl = xAt(m.ci_low), ch = xAt(m.ci_high);
        svg += `<line x1="${cl}" y1="${cy - 9}" x2="${cl}" y2="${cy + 9}" stroke="#f1c40f" stroke-width="1.5"/>`
          + `<line x1="${ch}" y1="${cy - 9}" x2="${ch}" y2="${cy + 9}" stroke="#f1c40f" stroke-width="1.5"/>`
          + `<line x1="${cl}" y1="${cy}" x2="${ch}" y2="${cy}" stroke="#f1c40f" stroke-width="1.5"><title>${escapeHtml(tip)}</title></line>`;
      }
      svg += `<text x="${x1 + 6}" y="${cy + 4}" font-size="10" fill="#9ad06a">${pctTxt(wr)}</text>`;
    }
  });
  return svg + '</svg>';
}

function matchupTable(rows) {
  if (!rows.length) return '<div class="emp">暂无对阵记录（需要自对弈历史）</div>';
  let h = '<table class="ev"><tr><th>A</th><th>B</th><th>比分(A-B)</th><th>局数</th>'
    + '<th>A 胜率</th><th>Wilson 95%</th><th>seeds</th><th>最近(UTC)</th></tr>';
  for (const m of rows) {
    const seeds = m.seeds || [];
    const seedTxt = seeds.length > 4 ? seeds.slice(0, 4).join(',') + `…(${seeds.length})`
      : (seeds.join(',') || '-');
    // reoriented > 0: some runs stored this pair with the sides swapped; rows
    // are canonicalised (alphabetical) so the numbers are already merged.
    const flip = m.reoriented
      ? ` <span class="mono" style="color:#888" title="${m.reoriented} 次运行的 A/B 方向相反，已合并">↔${m.reoriented}</span>` : '';
    h += `<tr><td>${escapeHtml(m.a)}${flip}</td><td>${escapeHtml(m.b)}</td>`
      + `<td class="mono">${m.a_wins}-${m.b_wins}</td><td>${m.games}</td>`
      + `<td class="${m.a_win_rate == null ? '' : (m.a_win_rate >= 0.5 ? 'ok' : 'bad')}">${pctTxt(m.a_win_rate)}</td>`
      + `<td class="mono">[${pctTxt(m.ci_low)}–${pctTxt(m.ci_high)}]</td>`
      + `<td class="mono">${escapeHtml(seedTxt)}</td>`
      + `<td>${escapeHtml(m.last_ts_utc || '-')}</td></tr>`;
  }
  return h + '</table>';
}

// Step line over the chronological run list; one tooltip per point. Runs
// without win-rate data (pure benchmark / generate) get no point.
function timelineChart(rows) {
  if (!rows.length) return '<div class="emp">暂无运行记录</div>';
  const pts = rows.filter(r => r.best_win_rate != null);
  if (pts.length < 2) {
    return `<div class="emp">可比较的胜率点不足（${pts.length} 个）— 至少两次自对弈 / 循环赛后显示时间线</div>`;
  }
  const W = CHART_W, H = 200, L = 46, R = 18, T = 14, B = 34;
  const vals = pts.map(p => p.best_win_rate);
  let lo = Math.max(0, Math.min(...vals) - 0.05);
  let hi = Math.min(1, Math.max(...vals) + 0.05);
  if (hi - lo < 0.1) { const c = (hi + lo) / 2; lo = Math.max(0, c - 0.05); hi = Math.min(1, c + 0.05); }
  const xAt = i => L + i * ((W - L - R) / (pts.length - 1));
  const yAt = v => H - B - (v - lo) * ((H - T - B) / Math.max(1e-9, hi - lo));
  let svg = `<svg viewBox="0 0 ${W} ${H}" class="chart-svg" style="max-width:${W}px" role="img">`;
  for (let g = 0; g <= 4; g++) {
    const gy = yAt(lo + g * (hi - lo) / 4);
    svg += `<line x1="${L}" y1="${gy}" x2="${W - R}" y2="${gy}" stroke="#2a2d33"/>`
      + `<text x="${L - 6}" y="${gy + 4}" font-size="9" fill="#778899" text-anchor="end">${Math.round((lo + g * (hi - lo) / 4) * 100)}%</text>`;
  }
  let path = `M${xAt(0)},${yAt(pts[0].best_win_rate)}`;
  for (let i = 1; i < pts.length; i++) {
    path += ` L${xAt(i)},${yAt(pts[i - 1].best_win_rate)} L${xAt(i)},${yAt(pts[i].best_win_rate)}`;
  }
  svg += `<path d="${path}" fill="none" stroke="#4e8cff" stroke-width="2"/>`;
  pts.forEach((p, i) => {
    const cx = xAt(i), cy = yAt(p.best_win_rate);
    const tip = `#${p.id} · ${p.kind}${p.stage ? ' · ' + p.stage : ''} · ${p.ts_utc || ''}`
      + ` · 最好胜率 ${pctTxt(p.best_win_rate)}`
      + (p.best_accuracy == null ? '' : ` · 最好准确率 ${p.best_accuracy}%`);
    svg += `<circle cx="${cx}" cy="${cy}" r="3.5" fill="#4e8cff"><title>${escapeHtml(tip)}</title></circle>`;
    if (pts.length <= 12 || i === 0 || i === pts.length - 1) {
      svg += `<text x="${cx}" y="${H - 16}" font-size="9" fill="#778899" text-anchor="middle">#${p.id}</text>`;
    }
  });
  svg += '</svg>';
  const skipped = rows.length - pts.length;
  return svg + `<div class="chart-note">x = 运行顺序（#id 为历史编号）· y = 该次运行的最好胜率`
    + (skipped ? ` · ${skipped} 次运行无胜率数据（如纯基准）未绘制` : '') + '</div>';
}

init();
