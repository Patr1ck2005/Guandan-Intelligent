// Teaching never invokes play/pass. Each panel conversation owns one snapshot.
(() => {
  const esc = LLMUI.escape;
  const style = document.createElement('style');
  style.textContent = `.coach-launch{position:fixed;bottom:18px;right:18px;z-index:800;background:#3258ad;color:white;padding:12px 18px;border:1px solid #7694d9;border-radius:8px;cursor:pointer}.coach-panel{position:fixed;right:18px;bottom:70px;width:min(480px,calc(100vw - 36px));max-height:80vh;overflow:auto;z-index:900;background:#18212f;color:#e2e9f4;border:1px solid #526787;border-radius:12px;padding:18px;box-shadow:0 10px 40px #0009;font:14px/1.6 system-ui}.coach-panel input,.coach-panel select,.coach-panel textarea{box-sizing:border-box;max-width:100%;background:#111a28;color:#e2e9f4;border:1px solid #526787;padding:6px;border-radius:4px}.coach-panel button{padding:7px 10px;cursor:pointer}.coach-panel label{display:block;margin:6px 0}.coach-panel pre,.coach-answer{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}.coach-panel details{padding:6px 0}.coach-notice{color:#f0c56e}.coach-answer{border-top:1px solid #42516a;padding:10px 0}.llm-status{font-size:12px;line-height:1.5;white-space:normal;color:#9ab6e2}`;
  document.head.append(style);
  style.textContent += '.coach-panel [hidden]{display:none!important}.coach-panel button{background:#315f9c;color:#fff;border:1px solid #7694d9;border-radius:4px}.coach-panel button:disabled{opacity:.5;cursor:wait}.coach-heading{position:sticky;top:-18px;background:#18212f;padding:10px 0;z-index:1}';
  const button = document.createElement('button');
  button.className = 'coach-launch'; button.id = 'coach-open'; button.textContent = '分析此局面 · 教练';
  document.body.append(button);
  const panel = document.createElement('section'); panel.className = 'coach-panel'; panel.hidden = true;
  panel.innerHTML = `<div class="coach-heading"><button id="coach-close" style="float:right">关闭</button><b>固定局面教练</b></div>
    <p>冻结你的玩家视角，解释合法候选。追问始终针对同一快照，不会替你出牌。</p>
    <label>服务 <select id="coach-provider"><option value="bai">B.AI</option><option value="deepseek">DeepSeek 官方</option><option value="custom">自定义</option></select></label>
    <label>模型 <input id="coach-model" type="text"></label>
    <details><summary>连接与推理配置</summary><label>基础地址 <input id="coach-base" type="url"></label><label>服务端密钥环境变量名 <input id="coach-env" type="text"></label><label>推理档位 <select id="coach-effort"><option>high</option><option>low</option><option>max</option><option>none</option></select></label></details>
    <label id="coach-view-label">玩家视角 <select id="coach-view"><option value="0">P0</option><option value="1">P1</option><option value="2">P2</option><option value="3">P3</option></select></label>
    <button id="coach-freeze">冻结当前局面</button><div id="coach-status" role="status" class="coach-notice"></div>
    <div id="coach-facts"></div><div id="coach-messages"></div>
    <label>问题或追问<textarea id="coach-question" rows="3" style="width:100%" maxlength="4000">这个局面我该如何取舍？请结合候选解释。</textarea></label><button id="coach-send" disabled>发送问题</button>`;
  document.body.append(panel);
  const el = id => document.getElementById('coach-'+id);
  const isArena = location.pathname === '/arena';
  el('view-label').hidden = !isArena;
  let frozen = null, source = null, busy = false, catalog;
  function preset() {
    const cfg = catalog.providers[el('provider').value];
    el('model').value = cfg.model; el('base').value = cfg.api_base_url; el('env').value = cfg.api_key_env;
  }
  LLMUI.ready.then(data => { catalog = data; preset(); }).catch(e => el('status').textContent = e.message);
  el('provider').onchange = preset;
  button.onclick = () => { panel.hidden = !panel.hidden; };
  el('close').onclick = () => { panel.hidden = true; };
  function currentSource() {
    if (!isArena) return {source:'game', perspective:0};
    const active = document.querySelector('.arena-row.on')?.id;
    const state = active === 'row-perfect' ? P : (active === 'row-table' ? T : C);
    if (!state.simId) throw new Error('请先在当前竞技场页签初始化模拟局面');
    return {source:'arena', sim_id:state.simId, perspective:Number(el('view').value)};
  }
  async function post(url, body) {
    const r = await fetch(url, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const data = await r.json(); if (!r.ok) throw new Error(data.error || '请求失败'); return data;
  }
  function setBusy(value) { busy = value; el('freeze').disabled = busy; el('send').disabled = busy || !frozen; }
  el('freeze').onclick = async () => {
    if (busy) return;
    setBusy(true); el('status').textContent = '正在冻结局面…';
    try {
      source = currentSource();
      frozen = await post('/api/coach/sessions', {...source, config:{provider:el('provider').value, model:el('model').value, api_base_url:el('base').value, api_key_env:el('env').value, reasoning_effort:el('effort').value, max_tokens:8192, timeout_s:60, max_retries:1}});
      const s = frozen.snapshot;
      el('status').textContent = `已冻结 P${s.player_id} · 第${s.round}局 / 第${s.trick}墩 · 快照 ${frozen.snapshot_id}`;
      el('facts').innerHTML = `<details><summary>引擎事实：${s.hand.length}张手牌，${frozen.evidence.length}个合法候选</summary><p>${esc(s.hand.map(c=>c.display).join(' '))}</p><p>其他玩家手牌数：${esc(JSON.stringify(s.other_hand_sizes))}</p><p>当前行动 P${s.current_player}；公开历史 ${s.actions.length} 条</p></details><details><summary>算法估计（启发式分数，胜率未知）</summary>${frozen.evidence.map(c=>`<p>#${c.id} ${esc(c.combo_type)} ${esc(c.cards.join(' '))} · 分数 ${c.score == null ? '未知' : Number(c.score).toFixed(2)} · 胜率未知</p>`).join('')}</details>`;
      el('messages').replaceChildren();
    } catch (e) { frozen = null; el('status').textContent = e.message; }
    finally { setBusy(false); }
  };
  el('send').onclick = async () => {
    if (busy || !frozen) return;
    const question = el('question').value.trim(); if (!question) return;
    setBusy(true); el('status').textContent = '正在生成解释（含重试最多60秒）…';
    try {
      const answer = await post(`/api/coach/sessions/${frozen.session_id}/messages`, {question});
      const block = document.createElement('div'); block.className = 'coach-answer';
      block.textContent = `你：${question}\n\n模型生成解释：\n${answer.answer}\n\n引用候选：${answer.candidate_ids.map(i=>'#'+i).join('、') || '无'}\n${answer.provider} / ${answer.model} · ${answer.elapsed_ms}ms · ${answer.usage.total_tokens ?? '未知'} tokens · 费用未知`;
      el('messages').append(block); el('question').value = '';
      el('status').textContent = answer.stale ? '当前牌局已变化；你仍在讨论旧快照。可点击“冻结当前局面”重新分析。' : '可继续追问；回答始终基于这个固定快照。';
    } catch (e) { el('status').textContent = e.message; }
    finally { setBusy(false); }
  };
  // Observe already-rendered state only; this never polls a route that advances play.
  setInterval(() => {
    if (!frozen || busy || panel.hidden) return;
    let stale = false;
    if (!isArena && typeof gameState !== 'undefined' && gameState) {
      const s = frozen.snapshot;
      stale = gameState.round !== s.round || gameState.trick !== s.trick ||
        JSON.stringify((gameState.my_hand || []).map(c=>c.id).sort((a,b)=>a-b)) !== JSON.stringify(s.hand.map(c=>c.id).sort((a,b)=>a-b));
    } else if (isArena) {
      try { stale = currentSource().sim_id !== source.sim_id; } catch(e) { stale = true; }
    }
    if (stale) el('status').textContent = '局面已变化；仍在讨论旧快照。可重新冻结当前局面。';
  }, 1500);
})();
