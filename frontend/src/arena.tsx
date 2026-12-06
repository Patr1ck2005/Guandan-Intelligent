import { useEffect, useState } from 'react'
import { api, errorText, modelOptions, read, type Selection, type Wire } from './api'
import { Coach } from './coach'
import { missingFunding, ModelPicker, type Model } from './models'
import { TaskStatus, useTask } from './tasks'
import { Candidates, Cards, DecisionStats, Notice, PlayingCard, rank, sortHand, useAction } from './ui'

const seats = [0, 1, 2, 3] as const
type Seat = typeof seats[number]
const deck = Array.from({length: 108}, (_, i) => i)
const tabs = { custom: '自定义', perfect: '确定推演', table: '真实牌桌' }
type Mode = keyof typeof tabs

export function Arena({ catalog }: { catalog?: Wire['Catalog'] }) {
  const [mode, setMode] = useState<Mode>('custom')
  const [visited, setVisited] = useState<Mode[]>(['custom'])
  const [profiles, setProfiles] = useState<Wire['PublicProfiles']['profiles']>({})
  const [defaultSelection, setDefaultSelection] = useState<Selection | null>(null)
  const [scenarios, setScenarios] = useState<Wire['ScenarioList']>()
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    Promise.all([
      read(api.GET('/arena/scenarios', { signal: controller.signal })),
      modelOptions(controller.signal),
    ]).then(([data, available]) => { setScenarios(data); setProfiles(available.profiles); setDefaultSelection(available.selection) })
      .catch(e => { if (!controller.signal.aborted) setError(errorText(e)) })
    return () => controller.abort()
  }, [])
  return <section className="section-stack">
    <div className="page-head"><p className="eyebrow">练习与推演</p><h1>竞技场</h1><p>摆出局面、推演不同打法，比较算法的判断。</p></div>
    <Notice>{error}</Notice>
    <div className="tabs">{(Object.keys(tabs) as Mode[]).map(id => <button key={id} aria-pressed={mode === id} onClick={() => {
      setMode(id); setVisited(old => old.includes(id) ? old : [...old,id])
    }}>{tabs[id]}</button>)}</div>
    {visited.map(id => <div key={id} hidden={mode !== id}><ArenaMode mode={id} scenarios={scenarios} catalog={catalog} profiles={profiles} defaultSelection={defaultSelection}/></div>)}
  </section>
}

function ArenaMode({ mode, scenarios, catalog, profiles, defaultSelection }: {
  mode: Mode; scenarios?: Wire['ScenarioList']; catalog?: Wire['Catalog']; profiles: Wire['PublicProfiles']['profiles']; defaultSelection: Selection | null
}) {
  const action = useAction()
  const work = useTask()
  const [models, setModels] = useState<Model[]>([{id: mode === 'perfect' ? 'informed' : 'blind'}])
  const [category, setCategory] = useState('')
  const [scenarioId, setScenarioId] = useState('')
  const [scenario, setScenario] = useState<Wire['Scenario']>()
  const [scenarioError, setScenarioError] = useState('')
  const [perspective, setPerspective] = useState<Seat>(0)
  const [sim, setSim] = useState<Wire['SimulatorSnapshot']>()
  const [selected, setSelected] = useState<number[]>([])
  const [coach, setCoach] = useState(false)
  const [showAll, setShowAll] = useState(mode !== 'table')
  const [unknownStep, setUnknownStep] = useState<Wire['SimStep']>()
  const options = scenarios?.scenarios.filter(s => !category || s.category === category) || []
  const id = scenarioId || options[0]?.id
  const result = work.task?.result?.type === 'arena_analysis' ? work.task.result.value : undefined
  const stale = result && (result.sim_id ? result.sim_id !== sim?.sim_id || result.state_revision !== sim.state_revision || result.perspective !== perspective :
    !result.summary.length && (result.scenario?.id !== id || result.perspective !== perspective))
  const current = sim?.players.find(p => p.is_current)
  useEffect(() => {
    if (mode === 'custom' || !id) return
    const controller = new AbortController()
    setScenario(undefined); setScenarioError('')
    read(api.GET('/arena/scenarios/{scenario_id}', { params: { path: { scenario_id: id } }, signal: controller.signal }))
      .then(data => { if (!controller.signal.aborted) setScenario(data) })
      .catch(e => { if (!controller.signal.aborted) setScenarioError(errorText(e)) })
    return () => controller.abort()
  }, [id, mode])

  function install(value: Wire['SimulatorSnapshot']) {
    setSim(value); setSelected([]); setUnknownStep(undefined); setPerspective(value.current_player as Seat)
  }
  function step(body: Wire['SimStep']) {
    void action.run(async () => {
      try { install(await read(api.POST('/arena/sim/step', { body }))) }
      catch (e) {
        if (e instanceof TypeError) setUnknownStep(body)
        else {
          setUnknownStep(undefined)
          if (sim) install(await read(api.POST('/arena/sim/state', { body: { sim_id: sim.sim_id } })))
        }
        throw e
      }
    })
  }
  function compare() {
    if (sim) void work.run(() => read(api.POST('/arena/sim/analyze', { body: { sim_id: sim.sim_id, models, perspective, state_revision: sim.state_revision } })))
    else if (id) void work.run(() => read(api.POST('/arena/analyze/scenario', { body: { scenario_id: id, models, perspective } })))
  }
  const playable = !action.busy && !unknownStep

  return <div className="arena-grid">
    <div className="section-stack">
      <Notice>{action.error || scenarioError}</Notice>
      {mode === 'custom' && <CustomBoard disabled={action.busy} create={body => void action.run(async () =>
        install(await read(api.POST('/arena/sim/init_custom', { body })))
      )}/>}
      {mode !== 'custom' && <section className="panel section-stack">
        <h2>{mode === 'perfect' ? '研究场景' : '场景牌桌'}</h2>
        <div className="fields model-fields">
          <label>分类<select value={category} onChange={e => { setCategory(e.target.value); setScenarioId(''); setSim(undefined) }}>
            <option value="">全部</option>{scenarios?.categories.map(value => <option key={value}>{value}</option>)}
          </select></label>
          <label>场景<select value={id || ''} onChange={e => { setScenarioId(e.target.value); setSim(undefined) }}>
            {!options.length && <option value="">没有场景</option>}
            {options.map(option => <option key={option.id} value={option.id}>{option.name}</option>)}
          </select></label>
        </div>
        {scenario && <>
          <p>{scenario.description}</p><div><strong>起始手牌</strong><Cards ids={scenario.hand.map(c => c.id)} level={scenario.level}/></div>
          {scenario.table.length > 0 && <div><strong>桌面</strong><Cards ids={scenario.table.map(c => c.id)} level={scenario.level}/></div>}
          {mode === 'perfect' && <details><summary>查看研究场景的其他手牌与参考解</summary>
            {Object.entries(scenario.opponents).map(([seat, hand]) => <div key={seat}><b>{seat}</b><Cards ids={hand.map(c => c.id)} level={scenario.level}/></div>)}
            <p>{scenario.reasoning}</p>
          </details>}
        </>}
        {mode === 'table' && id && <button disabled={action.busy} onClick={() => void action.run(async () =>
          install(await read(api.POST('/arena/sim/init', { body: { scenario_id: id } })))
        )}>{sim ? '重置场景' : '载入场景牌桌'}</button>}
      </section>}
      {sim && <section className="panel section-stack">
        <div className="section-head"><h2>私人模拟牌桌</h2><span className="badge">{showAll ? '研究视图' : '单座位视图'}</span></div>
        {mode === 'table' && <button className="quiet" onClick={() => { setShowAll(!showAll); setSelected([]) }}>{showAll ? '收起其他手牌' : '展开研究视图'}</button>}
        <p>第 {sim.trick_number} 墩 · 级牌 {rank(sim.level)} · {sim.round_over ? '已结算' : (sim.current_player + 1) + ' 号席出牌'}</p>
        {sim.table_combo && <div><strong>{sim.table_combo.type_cn}</strong><Cards ids={sim.table_combo.cards.map(c => c.id)} level={sim.level}/></div>}
        <div className="sim-hands">{sim.players.map(player => <div key={player.id}>
          <strong>{player.id + 1} 号席 · {player.hand_size} 张 {player.is_current && '· 当前'}</strong>
          {(showAll || player.id === perspective) && <div className="hand">{sortHand(player.hand,sim.level).map(card => !sim.round_over && current?.id === player.id ?
            <PlayingCard key={card.id} id={card.id} compact level={sim.level} selected={selected.includes(card.id)}
              disabled={!playable} choose={() => setSelected(old => old.includes(card.id) ? old.filter(i => i !== card.id) : [...old,card.id])}/> :
            <PlayingCard key={card.id} id={card.id} compact level={sim.level}/>)}</div>}
        </div>)}</div>
        {!sim.round_over && <div className="inline">
          <button className="primary" disabled={!playable || !selected.length} onClick={() => step({sim_id: sim.sim_id, state_revision: sim.state_revision, command_id: crypto.randomUUID(), card_ids: selected})}>模拟出牌</button>
          <button disabled={!playable || !sim.can_pass} onClick={() => step({sim_id: sim.sim_id, state_revision: sim.state_revision, command_id: crypto.randomUUID(), pass: true})}>模拟过牌</button>
          {unknownStep && <button onClick={() => step(unknownStep)}>核对上次动作</button>}
        </div>}
        {sim.trick_history.length > 0 && <details><summary>本墩行动</summary><ol className="play-log">
          {sim.trick_history.map((move, index) => <li key={index}>{move.player + 1} 号席 · {move.pass ? '过牌' : move.combo && <Cards ids={move.combo.cards.map(c => c.id)} level={sim.level}/>}</li>)}
        </ol></details>}
        {!sim.round_over && <button className="quiet" onClick={() => setCoach(!coach)}>{coach ? '收起教练' : '打开教练'}</button>}
        {coach && <Coach key={sim.sim_id + '-' + perspective} origin={{ source: 'arena', sim_id: sim.sim_id, perspective }} revision={sim.state_revision}/>}
      </section>}
    </div>
    <aside className="panel section-stack">
      <h2>比较模型</h2>
      <ModelPicker catalog={catalog} profiles={profiles} models={models} update={setModels} defaultSelection={defaultSelection}/>
      <label>分析视角<select value={perspective} onChange={e => { setPerspective(Number(e.target.value) as Seat); setSelected([]) }}>
        {seats.map(seat => <option key={seat} value={seat}>{seat + 1} 号席</option>)}
      </select></label>
      <div className="inline">
        <button className="primary" disabled={work.pending || missingFunding(models) || (mode === 'custom' ? !sim : !id)} onClick={compare}>比较当前局面</button>
        {mode === 'table' && <button disabled={work.pending || missingFunding(models)} onClick={() => void work.run(() =>
          read(api.POST('/arena/benchmark', { body: { models, category: category || undefined } }))
        )}>运行场景基准</button>}
      </div>
      <TaskStatus work={work}/>
      {stale && <Notice>结果来自之前的局面或视角。</Notice>}
      {result?.summary.length ? <JsonTable rows={result.summary}/> : result?.results.map((entry,index) => <div className="analysis-result" key={entry.model_id + index}>
        <h3>{entry.model_name}</h3>
        <p className="muted">{entry.pass_chosen ? '建议过牌' : '候选比较'}</p><DecisionStats metrics={entry.metrics}/>
        <Candidates entries={entry.candidates} level={sim?.level || scenario?.level}/>
      </div>)}
    </aside>
  </div>
}

function CustomBoard({ create, disabled }: { create: (value: Wire['CustomInit']) => void; disabled: boolean }) {
  const [groups, setGroups] = useState<number[][]>([[],[],[],[],[]])
  const [target, setTarget] = useState(0)
  const [level, setLevel] = useState(2)
  const [player, setPlayer] = useState<Seat>(0)
  const [leader, setLeader] = useState<Seat>(0)
  const [filter, setFilter] = useState('')
  const action = useAction()
  const [combo, setCombo] = useState('')
  const used = new Set(groups.flat())
  const remaining = deck.filter(id => !used.has(id))
  const available = remaining.filter(id => !filter || Math.floor(id % 54 / 13) === Number(filter))
  function assign(id: number) {
    setGroups(old => old.map((cards, i) => i === target ? [...cards,id] : cards))
  }
  function deal(fresh: boolean) {
    const next = fresh ? [[],[],[],[],[]] as number[][] : groups.map(g => [...g])
    const pile = fresh ? [...deck] : [...remaining]
    for (let i = pile.length - 1; i > 0; i--) { const random = Math.floor(Math.random() * (i + 1)); [pile[i],pile[random]] = [pile[random],pile[i]] }
    for (const seat of seats) while (next[seat].length < 27 && pile.length) next[seat].push(pile.pop()!)
    setGroups(next); setCombo('')
  }
  return <section className="panel section-stack">
    <h2>摆出一个局面</h2>
    <div className="inline"><button onClick={() => deal(true)}>随机发牌</button><button onClick={() => deal(false)}>分配剩余牌</button><button className="quiet" onClick={() => { setGroups([[],[],[],[],[]]); setCombo('') }}>清空</button></div>
    <div className="fields model-fields">
      <label>级牌<select value={level} onChange={e => setLevel(Number(e.target.value))}>{Array.from({length: 13}, (_, i) => <option key={i} value={i + 2}>{rank(i + 2)}</option>)}</select></label>
      <label>当前行动<select value={player} onChange={e => setPlayer(Number(e.target.value) as Seat)}>{seats.map(seat => <option key={seat} value={seat}>{seat + 1} 号席</option>)}</select></label>
      <label>桌面牌来自<select value={leader} onChange={e => setLeader(Number(e.target.value) as Seat)}>{seats.map(seat => <option key={seat} value={seat}>{seat + 1} 号席</option>)}</select></label>
      <label>分配到<select value={target} onChange={e => setTarget(Number(e.target.value))}>{seats.map(seat => <option key={seat} value={seat}>{seat + 1} 号席</option>)}<option value={4}>桌面</option></select></label>
    </div>
    <div className="sim-hands">{groups.map((g, index) => <div key={index}><b>{index === 4 ? '桌面' : (index + 1) + ' 号席'} · {g.length}</b>
      <div className="hand">{g.map(id => <PlayingCard key={id} level={level} id={id} compact choose={() =>
        setGroups(old => old.map((cards, i) => i === index ? cards.filter(card => card !== id) : cards))
      }/>)}</div></div>)}</div>
    <details><summary>剩余牌池（{remaining.length}）</summary>
      <label>按花色筛选<select value={filter} onChange={e => setFilter(e.target.value)}>
        <option value="">全部</option>{['梅花','方块','红桃','黑桃','王'].map((s,i) => <option key={s} value={i}>{s}</option>)}
      </select></label>
      <div className="hand">{available.map(id => <PlayingCard key={id} id={id} level={level} compact choose={() => assign(id)} disabled={target < 4 && groups[target].length >= 27}/>)}</div>
    </details>
    <Notice>{action.error || combo}</Notice>
    <div className="inline">
      <button className="primary" disabled={disabled || !groups[player].length} onClick={() => create({
        hands: Object.fromEntries(seats.map(seat => [String(seat),groups[seat]])),
        table: groups[4], level, table_player: leader, current_player: player,
      })}>开始推演</button>
      <button disabled={action.busy || !groups[4].length} onClick={() => void action.run(async () => {
        const result = await read(api.POST('/arena/check_combo', { body: { card_ids: groups[4], level } }))
        setCombo(result.valid ? '桌面牌型：' + result.combo_type : result.error)
      })}>检查桌面牌型</button>
    </div>
  </section>
}

export function JsonTable({ rows }: { rows: readonly Record<string, unknown>[] }) {
  const keys = Array.from(new Set(rows.slice(0,50).flatMap(row => Object.keys(row))))
  if (!rows.length) return <p className="muted">暂无记录。</p>
  return <div className="table-scroll"><table><thead><tr>{keys.map(key => <th key={key}>{key}</th>)}</tr></thead>
    <tbody>{rows.slice(0,50).map((row,index) => <tr key={index}>{keys.map(key => <td key={key}>{row[key] == null ? '—' : typeof row[key] === 'object' ? JSON.stringify(row[key]) : String(row[key])}</td>)}</tr>)}</tbody>
  </table>{rows.length > 50 && <p className="muted">显示前 50 条。</p>}</div>
}
