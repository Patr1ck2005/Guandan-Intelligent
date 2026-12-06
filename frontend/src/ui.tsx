import { useRef, useState, type ReactNode } from 'react'
import { errorText, type Selection, type Wire } from './api'

export const statusLabels: Record<string, string> = {
  lobby: '等待开局', active: '对局中', tribute: '进贡阶段',
  round_over: '本局结算', complete: '整场结束', paused: '已暂停', closed: '已结束',
}

export const combos: Record<string, string> = {
  SINGLE: '单张', PAIR: '对子', TRIPLE: '三张', TRIPLE_PAIR: '三带二',
  STRAIGHT: '顺子', CONSECUTIVE_PAIRS: '连对', CONSECUTIVE_TRIPLES: '钢板',
  NORMAL_BOMB: '炸弹', STRAIGHT_FLUSH: '同花顺', ROCKET: '四王炸', PASS: '过牌',
}

const ranks = ['2','3','4','5','6','7','8','9','10','J','Q','K','A']
const suits = ['♣','♦','♥','♠']
const suitNames = ['梅花','方块','红桃','黑桃']
export const rank = (n: number) => ranks[n - 2] || String(n)
export const cardLabel = (id: number) => id % 54 >= 52 ? (id % 54 === 52 ? '小王' : '大王') : suits[Math.floor(id % 54 / 13)] + ranks[id % 54 % 13]
export const sortHand = (cards: readonly Wire['Card'][], level: number) => cards.slice().sort((a,b) => {
  const strength = (id: number) => id % 54 >= 52 ? (id % 54 - 36) : (id % 54 % 13 + 2 === level ? 15 : id % 54 % 13 + 2)
  return strength(b.id) - strength(a.id) || a.id - b.id
})

export function PlayingCard({ id, level, selected, disabled, choose, compact = false }: {
  id: number; level?: number; selected?: boolean; disabled?: boolean; choose?: () => void; compact?: boolean
}) {
  const n = id % 54
  const joker = n >= 52
  const suit = Math.floor(n / 13)
  const face = joker ? (n === 52 ? '小王' : '大王') : ranks[n % 13]
  const wild = suit === 2 && n % 13 + 2 === level && !joker
  const label = joker ? face : suitNames[suit] + face + (wild ? '配牌' : '')
  const pip = joker ? '★' : suits[suit]
  const name = 'card' + (suit === 1 || suit === 2 || n === 53 ? ' red' : '') + (compact ? ' compact' : '') + (wild ? ' wild' : '') + (selected ? ' selected' : '')
  const content = <><b>{face}</b>{!joker && <span aria-hidden="true">{suits[suit]}</span>}{wild && <i>配</i>}</>
  return choose
    ? <button type="button" className={name} aria-label={label} data-card-id={id} data-pip={pip} aria-pressed={Boolean(selected)} onClick={choose} disabled={disabled}>{content}</button>
    : <span className={name} role="img" aria-label={label}>{content}</span>
}

export function Cards({ ids, level, compact = true }: { ids: readonly number[]; level?: number; compact?: boolean }) {
  return <span className="card-line">{ids.map(id => <PlayingCard key={id} id={id} level={level} compact={compact}/>)}</span>
}

export function Notice({ children }: { children?: ReactNode }) {
  return children ? <p className="notice" role="status">{children}</p> : null
}

export function useAction() {
  const lock = useRef(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function run(work: () => Promise<void>) {
    if (lock.current) return
    lock.current = true
    setBusy(true); setError('')
    try { await work() }
    catch (e) { setError(errorText(e)) }
    finally { lock.current = false; setBusy(false) }
  }
  return { busy, error, run }
}

export function Support({ profiles, value, onChange }: {
  profiles: Wire['PublicProfiles']['profiles']; value: Selection | null; onChange: (next: Selection | null) => void
}) {
  const [draft, setDraft] = useState<Omit<Selection, 'funding'> & { funding: string }>({ profile: value?.profile || '', model: value?.model || '', funding: value?.funding || '', speed: value?.speed || 'standard' })
  const models = profiles[draft.profile]?.models || []
  function update(next: typeof draft) {
    setDraft(next)
    if (next.profile && next.model && (next.funding === 'site' || next.funding === 'personal')) {
      onChange({ ...next, funding: next.funding })
    } else onChange(null)
  }
  return <div className="fields model-fields">
    <label>模型服务<select value={draft.profile} onChange={event => {
      const profile = event.target.value
      update({ ...draft, profile, model: profiles[profile]?.models[0] || '', funding: '' })
    }}><option value="">选择服务</option>{Object.entries(profiles).map(([id, profile]) => <option value={id} key={id}>{profile.label}</option>)}</select></label>
    <label>模型<select value={draft.model} onChange={event => update({ ...draft, model: event.target.value })}>
      {!models.length && <option value="">请选择服务</option>}{models.map(model => <option key={model}>{model}</option>)}</select></label>
    <label>付费来源<select value={draft.funding} onChange={event => update({ ...draft, funding: event.target.value })}>
      <option value="">请选择</option><option value="site" disabled={profiles[draft.profile]?.site_available === false}>站点额度</option><option value="personal">个人 Key</option>
    </select></label>
    <label>推理档位<select value={draft.speed} onChange={event => update({ ...draft, speed: event.target.value === 'quick' ? 'quick' : 'standard' })}>
      <option value="standard">标准</option><option value="quick">快速试用</option>
    </select></label>
  </div>
}

export function Candidates({ entries, level, onSelect }: {
  entries: readonly Wire['Candidate'][]; level?: number; onSelect?: (ids: number[]) => void
}) {
  if (!entries.length) return <p className="muted">这个局面没有返回候选出牌。</p>
  return <ol className="candidates">{entries.map((candidate, i) => <li key={candidate.card_ids.join(',') + '-' + i}>
    <div><strong>{combos[candidate.combo_type] ?? candidate.combo_type}</strong>
      <Cards ids={candidate.card_ids} level={level}/>
      {candidate.win_rate != null && <small>模拟估计 {(candidate.win_rate * 100).toFixed(1)}%</small>}
      {candidate.win_rate == null && candidate.score != null && <small>算法评分 {candidate.score.toFixed(2)}</small>}
    </div>
    {candidate.reasoning && <p>{candidate.reasoning}</p>}
    {onSelect && candidate.card_ids.length > 0 && <button className="quiet" onClick={() => onSelect(candidate.card_ids)}>选中这些牌</button>}
  </li>)}</ol>
}

export function DecisionStats({ metrics }: { metrics: Record<string, unknown> }) {
  const model = typeof metrics.model === 'string' ? metrics.model : null
  const usage = metrics.usage && typeof metrics.usage === 'object' ? metrics.usage as Record<string, unknown> : {}
  const tokens = typeof usage.total_tokens === 'number' ? usage.total_tokens : metrics.tokens
  const latency = metrics.elapsed_ms
  const cost = metrics.cost_usd
  const source = metrics.fallback ? '合法回退' : metrics.cache_hit ? '缓存' : metrics.decision_source === 'forced' ? '规则强制' : model ? '模型调用' : '算法'
  return <small className="muted">{model ? model + ' · ' : ''}{source} · {typeof latency === 'number' ? Math.round(latency) + ' ms' : '延迟未知'}
    {model || metrics.fallback || metrics.cache_hit ? ' · ' + (metrics.usage_known !== false && typeof tokens === 'number' ? tokens + ' tokens' : '用量未知') + ' · ' +
      (typeof cost === 'number' ? 'US$ ' + cost : '费用未知') : ''}
    {typeof metrics.error_category === 'string' && ' · ' + metrics.error_category}
  </small>
}
