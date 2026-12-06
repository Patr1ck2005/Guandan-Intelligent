import { useEffect, useState } from 'react'
import { api, errorText, modelOptions, read, type Selection, type Wire } from './api'
import { JsonTable } from './arena'
import { missingFunding, ModelPicker, type Model } from './models'
import { TaskStatus, useTask } from './tasks'
import { Notice, useAction } from './ui'

const modes = { benchmark: '场景基准', match: '自对弈', league: '循环赛', generate: '生成题库', regression: '回归', tuner: '调参', history: '历史与导出', charts: '基准图表' }
type Mode = keyof typeof modes
const eraLabels: Record<string,string> = { current: '现行规则', 'pre-fix': '旧规则', unknown: '规则版本未知' }

export function EvalLab({ catalog }: { catalog?: Wire['Catalog'] }) {
  const [mode, setMode] = useState<Mode>('benchmark')
  const [lastRun, setLastRun] = useState<number>()
  const [profiles, setProfiles] = useState<Wire['PublicProfiles']['profiles']>({})
  const [defaultSelection, setDefaultSelection] = useState<Selection | null>(null)
  const [visited, setVisited] = useState<Mode[]>(['benchmark'])
  const rule = catalog?.rules_version
  useEffect(() => {
    const controller = new AbortController()
    modelOptions(controller.signal).then(value => { setProfiles(value.profiles); setDefaultSelection(value.selection) }).catch(() => {})
    return () => controller.abort()
  }, [])
  return <section className="section-stack">
    <div className="page-head"><p className="eyebrow">管理员 · 算法研究</p><h1>评测实验室</h1><p>复现对比结果，按规则版本查看历史。{rule && ' 当前规则 ' + rule}</p></div>
    <div className="tabs">{(Object.keys(modes) as Mode[]).map(key => <button aria-pressed={mode === key} key={key} onClick={() => {
      setMode(key); setVisited(old => old.includes(key) ? old : [...old,key])
    }}>{modes[key]}</button>)}</div>
    {visited.map(key => <div key={key} hidden={key !== mode}>{key === 'history' ? <History key={lastRun} lastRun={lastRun}/> :
      key === 'charts' ? <Charts/> : <Experiment mode={key} profiles={profiles} catalog={catalog} onRun={setLastRun} defaultSelection={defaultSelection}/>}</div>)}
  </section>
}

function Experiment({ mode, profiles, catalog, onRun, defaultSelection }: {
  mode: Exclude<Mode,'history' | 'charts'>; profiles: Wire['PublicProfiles']['profiles']; catalog?: Wire['Catalog']; onRun: (id: number) => void; defaultSelection: Selection | null
}) {
  const work = useTask()
  const action = useAction()
  const [models, setModels] = useState<Model[]>(mode === 'match' || mode === 'league' ? [{id:'blind'},{id:'mc'}] : [{id:'blind'}])
  const [regression, setRegression] = useState<Wire['RegressionLatest']>()
  const [best, setBest] = useState<Wire['TunerBest']>()
  const [bank, setBank] = useState<Wire['ResearchScenarios']>()
  const [applied, setApplied] = useState<Wire['WeightsApplied']>()
  const [notice, setNotice] = useState('')
  const payload = work.task?.result?.type === 'evaluation' ? work.task.result.value : undefined
  const run = payload?.run_id
  useEffect(() => { if (run != null) onRun(run) }, [run,onRun])

  const refresh = () => void action.run(async () => {
    if (mode === 'regression') setRegression(await read(api.GET('/eval/regression/latest')))
    if (mode === 'tuner') setBest(await read(api.GET('/eval/tuner/best')))
    if (mode === 'generate' || mode === 'benchmark') setBank(await read(api.GET('/eval/scenarios')))
  })
  const usesModels = mode === 'benchmark' || mode === 'match' || mode === 'league'
  return <div className="arena-grid">
    <form className="panel fields" onSubmit={event => {
      event.preventDefault()
      const form = new FormData(event.currentTarget)
      const n = (key: string) => Number(form.get(key))
      const string = (key: string) => String(form.get(key) || '') || undefined
      const seed = n('seed')
      if (mode === 'benchmark') void work.run(() => read(api.POST('/eval/benchmark', { body: {
        models, category: string('category'), source: string('source'), difficulty: string('difficulty'), max_scenarios: n('max_scenarios'),
      }})))
      if (mode === 'match') void work.run(() => read(api.POST('/eval/match', { body: { a: models[0], b: models[1], n_games: n('games'), seed, max_workers: 1 } })))
      if (mode === 'league') void work.run(() => read(api.POST('/eval/round_robin', { body: { models, n_games: n('games'), seed, max_workers: 1 } })))
      if (mode === 'generate') void work.run(() => read(api.POST('/eval/scenarios/generate', { body: { n: n('scenarios'), level:n('level'), max_cards:n('max_cards'), time_limit_ms:n('timeout'), seed } })))
      if (mode === 'regression') void work.run(() => read(api.POST('/eval/regression', { body: { match_n_games: n('games'), seed } })))
      if (mode === 'tuner') void work.run(() => read(api.POST('/eval/tuner', { body: { max_candidates:n('candidates'), games_per_candidate:n('games'), max_seconds:n('seconds'), seed, max_workers: 1 } })))
    }}>
      <h2>{modes[mode]}</h2>
      {usesModels && <ModelPicker catalog={catalog} profiles={profiles} models={models} update={setModels} defaultSelection={defaultSelection}
        min={mode === 'benchmark' ? 1 : 2} max={mode === 'match' ? 2 : 4}/>}
      {mode === 'benchmark' && <div className="fields model-fields">
        <label>题库分类<input name="category" placeholder="全部"/></label>
        <label>来源<input name="source" placeholder="全部"/></label>
        <label>难度<input name="difficulty" placeholder="全部"/></label>
        <NumberField name="max_scenarios" label="题目上限（0 为全部）" min={0} max={2000} initial={20}/>
      </div>}
      {['match','league','tuner','regression'].includes(mode) && <NumberField name="games" label={mode === 'tuner' ? '每组权重局数' : '对局数'} min={1} max={mode === 'tuner' ? 60 : mode === 'regression' ? 10 : 20} initial={mode === 'regression' ? 3 : 1}/>}
      {mode === 'generate' && <div className="fields model-fields">
        <NumberField name="scenarios" label="生成题数" min={1} max={50} initial={10}/>
        <NumberField name="level" label="级牌" min={2} max={14} initial={2}/>
        <NumberField name="max_cards" label="每席最大牌数" min={1} max={8} initial={4}/>
        <NumberField name="timeout" label="单题计算预算（ms）" min={100} max={5000} initial={1000}/>
      </div>}
      {mode === 'tuner' && <div className="fields model-fields">
        <NumberField name="candidates" label="权重组合上限" min={1} max={60} initial={12}/>
        <NumberField name="seconds" label="总预算（秒）" min={30} max={1200} initial={120}/>
      </div>}
      {mode !== 'benchmark' && <NumberField name="seed" label="随机种子" initial={mode === 'regression' ? 4242 : 0}/>}
      <button className="primary" disabled={work.pending || missingFunding(models)}>开始{modes[mode]}</button>
    </form>
    <div className="panel section-stack">
      <h2>运行结果</h2>
      <TaskStatus work={work}/>
      {payload && <><p>历史记录 #{payload.run_id}</p><details open><summary>本次结果</summary><pre>{JSON.stringify(payload.result, null, 2)}</pre></details></>}
      {!payload && !work.pending && <p className="muted">运行后可在这里查看结果。</p>}
      {['benchmark','generate','regression','tuner'].includes(mode) && <button disabled={action.busy} onClick={refresh}>
        {mode === 'tuner' ? '读取最佳权重' : mode === 'regression' ? '读取最近回归' : '读取题库'}</button>}
      {regression && <p>最近回归：{regression.verdict || '暂无'} · 基线 {regression.baseline_run_id ?? '未设定'}</p>}
      {bank && <details><summary>题库（{bank.scenarios.length} 题）</summary><JsonTable rows={bank.scenarios}/></details>}
      {best?.best && <details><summary>最佳权重</summary><pre>{JSON.stringify(best.best, null, 2)}</pre></details>}
      {best?.run && <button disabled={action.busy} onClick={() => {
        const id = best.run?.id
        if (!id || !window.confirm('保存这组权重，供之后的新任务使用？')) return
        void action.run(async () => {
          const result = await read(api.POST('/eval/tuner/apply', { body: { run_id:id } }))
          setApplied(result); setNotice(result.note)
        })
      }}>应用最佳权重到默认值</button>}
      <Notice>{action.error || notice}</Notice>
      {applied && <JsonTable rows={Object.entries(applied.diff).map(([parameter,diff]) => ({parameter,...diff}))}/>}
    </div>
  </div>
}

function NumberField({ name, label, min, max, initial }: { name: string; label: string; min?: number; max?: number; initial: number }) {
  return <label>{label}<input name={name} type="number" min={min} max={max} defaultValue={initial} required/></label>
}

function History({ lastRun }: { lastRun?: number }) {
  const [era,setEra] = useState('current')
  const [history,setHistory] = useState<Wire['ResearchRun'][]>([])
  const [current,setCurrent] = useState<Wire['ResearchRun']>()
  const [notice,setNotice] = useState('')
  const action = useAction()
  useEffect(() => {
    const controller = new AbortController()
    read(api.GET('/eval/history', { params: { query: { limit: 200 } },signal:controller.signal }))
      .then(data => { if (!controller.signal.aborted) setHistory(data.runs) })
      .catch(e => { if (!controller.signal.aborted) setNotice(errorText(e)) })
    return () => controller.abort()
  }, [])
  const eras = Array.from(new Set(['current','pre-fix','unknown',...history.map(run => run.rules_era)]))
  const options = history.filter(run => run.rules_era === era)
  return <div className="arena-grid">
    <section className="panel fields">
      <h2>评测记录</h2>
      {lastRun != null && <p className="muted">本次最新记录 #{lastRun}</p>}
      <label>规则分期<select value={era} onChange={e => { setEra(e.target.value); setCurrent(undefined) }}>
        {eras.map(key => <option value={key} key={key}>{eraLabels[key] || key}</option>)}
      </select></label>
      {!options.length && <p className="muted">此规则分期没有记录。</p>}
      <ul className="plain history-list">{options.map(run => <li key={run.id}><button disabled={action.busy} onClick={() => void action.run(async () => {
        setCurrent(await read(api.GET('/eval/history/{run_id}', { params: { path: { run_id:run.id } } })))
      })}>#{run.id} · {run.kind} · {run.ts_utc.slice(0,10)}</button></li>)}</ul>
      <Notice>{action.error || notice}</Notice>
    </section>
    <section className="panel section-stack"><h2>记录详情</h2>
      {current ? <>
        <p>#{current.id} · {current.kind} · {eraLabels[current.rules_era] || current.rules_era}</p>
        <div className="inline">{(['json','csv','html'] as const).map(format => <a className="button" key={format}
          href={'/api/v1/eval/export/' + current.id + '?format=' + format} download>导出 {format.toUpperCase()}</a>)}</div>
        {current.rules_era === 'current' && current.kind === 'regression' && <button disabled={action.busy} onClick={() => void action.run(async () => {
          await read(api.POST('/eval/regression/baseline', { body: { run_id: current.id } }))
          setNotice('已设为回归基线 #' + current.id)
        })}>设为回归基线</button>}
        <JsonTable rows={current.models}/>
        <details><summary>运行配置与摘要</summary><pre>{JSON.stringify({ params:current.params,summary:current.summary },null,2)}</pre></details>
      </> : <p className="muted">选择一条记录继续。</p>}
    </section>
  </div>
}

function Charts() {
  const [era, setEra] = useState('current')
  const [data, setData] = useState<Wire['ResearchCharts']>()
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setData(undefined); setError('')
    read(api.GET('/eval/benchmark/summary', { params: { query: { era } }, signal:controller.signal }))
      .then(result => { if (!controller.signal.aborted) setData(result) })
      .catch(e => { if (!controller.signal.aborted) setError(errorText(e)) })
    return () => controller.abort()
  }, [era])
  const eras = Array.from(new Set(['current','pre-fix','unknown',...Object.keys(data?.available_eras || {})]))
  return <section className="panel section-stack">
    <h2>基准图表</h2>
    <label>规则分期<select value={era} onChange={event => setEra(event.target.value)}>
      {eras.map(id => <option value={id} key={id}>{eraLabels[id] || id}</option>)}
    </select></label>
    <Notice>{error}</Notice>
    {data && <><p className="muted">{data.rules_era_note} · 扫描 {data.runs_scanned} 条</p>
      <h3>排行榜</h3><JsonTable rows={data.ladder}/>
      <h3>对战比较</h3><JsonTable rows={data.matchups}/>
      <h3>历次表现</h3><Timeline runs={data.timeline}/>
      <details><summary>查看逐次数字</summary><JsonTable rows={data.timeline}/></details>
      <h3>决策级基准</h3><JsonTable rows={data.decision}/>
    </>}
  </section>
}

function Timeline({ runs }: { runs: Wire['ResearchCharts']['timeline'] }) {
  const series = [
    { field:'best_win_rate', label:'评测中最高胜率', color:'#226148', scale:100 },
    { field:'best_accuracy', label:'题库最高准确率', color:'#9b432b', scale:1 },
  ]
  const points = series.map(({field, scale}) => runs.flatMap((run,index) => {
    const value = run[field]
    return typeof value === 'number' && value >= 0 && value <= 100/scale
      ? [{ x:60+index*550/Math.max(runs.length-1,1), y:170-value*scale*1.4, caption:'#'+String(run.id)+' · '+(value*scale).toFixed(1)+'%' }]
      : []
  }))
  if (!points.some(values => values.length)) return <p className="muted">此分期暂无可绘制的结果。</p>
  return <figure className="timeline">
    <svg viewBox="0 0 640 195" role="img" aria-label="同一规则分期的历史胜率和题库准确率，纵轴为百分比">
      {[0,25,50,75,100].map(value => <g key={value}>
        <line x1="58" x2="615" y1={170-value*1.4} y2={170-value*1.4} stroke="#dbd3c0"/>
        <text x="50" y={174-value*1.4} textAnchor="end" fill="#575e54" fontSize="12">{value}%</text>
      </g>)}
      {series.map(({field,color},i) => <g key={field}>
        {points[i].map(({x,y,caption},index) => i === 0
          ? <circle key={index} cx={x} cy={y} r="3.8" fill={color}><title>{caption}</title></circle>
          : <polygon key={index} points={[[x,y-4],[x+4,y],[x,y+4],[x-4,y]].map(point => point.join(',')).join(' ')} fill={color}><title>{caption}</title></polygon>)}
      </g>)}
    </svg>
    <figcaption>● {series[0].label}　◆ {series[1].label}　·　按运行时间排列</figcaption>
  </figure>
}
