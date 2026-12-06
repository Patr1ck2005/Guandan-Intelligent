import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, errorText, read, type Wire } from './api'
import { TaskStatus, useTask } from './tasks'
import { Candidates, Cards, combos, Notice, rank, sortHand } from './ui'

interface Position { rid: string; number: number; step: number }

export function ReplayPage() {
  const [query, update] = useSearchParams()
  const [list, setList] = useState<Wire['ReplayRoom'][]>([])
  const [next, setNext] = useState<number | null>(0)
  const [offset, setOffset] = useState(0)
  const [reading, setReading] = useState(true)
  const [failure, setFailure] = useState('')
  const rid = query.get('room')
  const number = Number(query.get('round'))
  const step = Number(query.get('step'))
  const position = rid && number > 0 && Number.isSafeInteger(number) && step >= 0 && Number.isSafeInteger(step) ? { rid, number, step } : null
  useEffect(() => {
    const controller = new AbortController()
    setReading(true)
    read(api.GET('/replays', { params: { query: { offset } }, signal: controller.signal }))
      .then(data => {
        if (controller.signal.aborted) return
        setList(previous => offset === 0 ? data.rooms : [...previous,...data.rooms.filter(r => !previous.some(old => old.room_id === r.room_id))])
        setNext(data.next_offset)
        setFailure('')
      }).catch(e => { if (!controller.signal.aborted) setFailure(errorText(e)) })
      .finally(() => { if (!controller.signal.aborted) setReading(false) })
    return () => controller.abort()
  }, [offset])
  const change = ({rid, number, step}: Position) => update({ room: rid, round: String(number), step: String(step) })
  return <section className="section-stack">
    <div className="page-head"><p className="eyebrow">对局记录</p><h1>我的复盘</h1><p>回看自己的手牌和当时桌上可见的信息。</p></div>
    <Notice>{failure}</Notice>
    {position && <ReplayPosition key={position.rid + '/' + position.number} at={position} change={change}/>}
    <div className="panel section-stack">
      <div className="section-head"><h2>已完成的局</h2>{rid && <Link to="/replays">所有牌桌</Link>}</div>
      {list.filter(room => !rid || room.room_id === rid).map(room => <div className="replay-list-item" key={room.room_id}>
        <h3>{room.name}</h3><p className="muted">{room.seat + 1} 号席 · {room.rounds.length} 局</p>
        <ul className="plain">{room.rounds.map(round => <li className="section-head" key={round.round_number}>
          <span>第 {round.round_number} 局 · {round.winning_team === room.seat % 2 ? '本队胜' : '对方胜'} · 升 {round.level_change} 级</span>
          {round.steps == null ? <span className="muted">仅有结算</span> :
            <button onClick={() => change({rid: room.room_id, number: round.round_number, step: 0})}>查看第 {round.round_number} 局</button>}
        </li>)}</ul>
      </div>)}
      {!list.length && <p className="muted">{reading ? '正在读取对局…' : '还没有完成的对局。'}</p>}
      {next != null && next > offset && <button disabled={reading} onClick={() => setOffset(next)}>加载更多</button>}
    </div>
  </section>
}

function ReplayPosition({ at, change }: { at: Position; change: (next: Position) => void }) {
  const [snapshot, setSnapshot] = useState<Wire['ReplayPosition']>()
  const [failure, setFailure] = useState('')
  const [jump, setJump] = useState(String(at.step))
  const work = useTask()
  const { rid, number, step } = at
  const active = snapshot?.step === step ? snapshot : undefined
  useEffect(() => {
    const controller = new AbortController()
    setJump(String(step))
    setFailure('')
    read(api.GET('/replays/{rid}/{number}/{step}', { params: { path: { rid, number, step } }, signal: controller.signal }))
      .then(data => { if (!controller.signal.aborted) setSnapshot(data) })
      .catch(e => { if (!controller.signal.aborted) setFailure(errorText(e)) })
    return () => controller.abort()
  }, [rid, number, step])
  const game = active?.game
  const result = work.task?.result?.type === 'analysis' ? work.task.result.value : undefined
  const go = (next: number) => change({ rid, number, step: next })
  return <section className="panel section-stack">
    <div className="section-head"><h2>第 {number} 局</h2><span className="badge">本人视角</span></div>
    <Notice>{failure}</Notice>
    {!active && !failure && <p role="status">正在重建第 {step} 步…</p>}
    {active && game && <>
      <div className="inline"><button disabled={!step} onClick={() => go(step - 1)}>上一步</button>
        <b>{step} / {active.steps} 步</b><button disabled={step >= active.steps} onClick={() => go(step + 1)}>下一步</button>
        <button disabled={step >= active.steps} onClick={() => go(active.steps)}>到结算</button></div>
      <form className="inline" onSubmit={event => { event.preventDefault(); go(Number(jump)) }}>
        <label>查看步骤<input type="number" min={0} max={active.steps} step={1} required value={jump} onChange={e => setJump(e.target.value)}/></label>
        <button>跳转</button>
      </form>
      {Object.keys(active.trick_starts).length > 1 && <label>按墩跳转<select value={game.trick} onChange={e => go(active.trick_starts[e.target.value])}>
        {Object.keys(active.trick_starts).map(trick => <option key={trick} value={trick}>第 {trick} 墩</option>)}
      </select></label>}
      <p>第 {game.trick} 墩 · 级牌 {rank(game.level)} · {game.round_over ? '本局结算' : (game.current_player + 1) + ' 号席行动'}</p>
      <p className="muted">{Object.entries(game.other_hand_sizes).map(([seat, count]) => (Number(seat) + 1) + ' 号席 ' + count + ' 张').join(' · ')}</p>
      <div><strong>我的手牌</strong><div className="hand"><Cards ids={sortHand(game.hand,game.level).map(c => c.id)} level={game.level}/></div></div>
      {game.table.combo && <div><strong>{combos[game.table.combo.type] || game.table.combo.type}</strong><Cards ids={game.table.combo.cards} level={game.level}/></div>}
      <details><summary>已发生的行动与进贡</summary>
        <ol className="play-log">{game.actions.map(event => <li key={event.seq}><b>第 {event.trick} 墩 · {event.player + 1} 号席</b>
          {event.type === 'pass' ? '过牌' : <Cards ids={event.cards} level={game.level}/>}</li>)}</ol>
        {game.tribute.length > 0 && <ul className="plain">{game.tribute.map((event, i) => <li key={i}>
          第 {String(event.round)} 局 · {event.anti_tribute ? '抗贡' : Array.isArray(event.exchanges) ? event.exchanges.map(item => item && typeof item === 'object' && !Array.isArray(item) ? String(item.paid ?? '') + (item.returned ? ' / 还 ' + String(item.returned) : '') : '').join('、') || '无需进贡' : '进贡'}
        </li>)}</ul>}
      </details>
      {active.can_analyze && <button disabled={work.pending} onClick={() => void work.run(() =>
        read(api.POST('/replays/{rid}/{number}/{step}/analyze', { params: { path: { rid, number, step } }, body: { kind: 'mc' } }))
      )}>比较这一步的候选</button>}
      <TaskStatus work={work}/>
      {result?.replay_step === step && <Candidates entries={result.candidates} level={game.level}/>}
      {result && result.replay_step !== step && <Notice>分析属于第 {result.replay_step} 步。返回该步可以查看。</Notice>}
    </>}
  </section>
}
