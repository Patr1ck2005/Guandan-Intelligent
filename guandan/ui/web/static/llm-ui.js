// One public schema and provider catalog for game, arena, evaluation and coach.
window.LLMUI = {
  ready: fetch('/api/llm/profiles').then(r => { if (!r.ok) throw new Error('LLM配置读取失败'); return r.json(); }),
  escape(value) { const d = document.createElement('span'); d.textContent = String(value ?? ''); return d.innerHTML.replace(/"/g, '&quot;'); },
  fields(data) {
    const order = ['provider','model','api_base_url','api_key_env','reasoning_effort','mode','max_tokens','timeout_s','max_retries','use_cache'];
    return Object.entries(data.params).sort(([a],[b])=>(order.includes(a)?order.indexOf(a):99)-(order.includes(b)?order.indexOf(b):99)).map(([key,p])=>({key,...p,dflt:p.default,opts:p.options}));
  },
  metrics(m) {
    if (!m || !m.provider) return '';
    const esc = this.escape;
    const source = {llm:'真实LLM', cache:'缓存命中', fallback:'启发式回退', forced:'规则强制过牌'}[m.decision_source] || '';
    return `<div class="llm-status">${esc(m.provider)} / ${esc(m.model)} · ${source} · ${m.usage_known === false ? '用量未知' : esc(m.tokens || 0)+' tokens'} · 费用未知${m.error_category ? ' · '+esc(m.error_category) : ''}</div>` +
      (m.explanation ? `<div class="llm-status">模型生成解释：${esc(m.explanation)}</div>` : '');
  }
};
LLMUI.ready.catch(() => {});
