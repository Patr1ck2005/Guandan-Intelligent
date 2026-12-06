import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { ApiError, api, errorText, getSession, modelOptions, read, roomParams, type Selection, type Wire } from './api'
import { Coach } from './coach'
import { TaskStatus, useTask } from './tasks'
import { Candidates, Cards, combos, DecisionStats, Notice, PlayingCard, rank, sortHand, statusLabels, Support, useAction } from './ui'

const seatLabels = ['你', '下家', '搭档', '上家']
const pauseLabels: Record<string, string> = { restart: '服务已重启，房主可恢复牌桌。', offline: '所有真人离线，回桌后继续。', account_disabled: '房主的账号已暂停。' }
const teamName = (seat: number) => seat % 2 === 0 ? '甲队' : '乙队'

export function RoomPage() {
  const { rid } = useParams()
  return rid ? <Table key={rid} rid={rid}/> : <Link to="/">返回大厅</Link>
}

function Table({ rid }: { rid: string }) {
  const params = roomParams(rid)
  const navigate = useNavigate()
  const location = useLocation()
  const [room, setRoom] = useState<Wire['Room']>()
  const [net, setNet] = useState('')
  const [offline, setOffline] = useState(false)
  const [invite, setInvite] = useState<string>(location.state?.invite || '')
  const [notice, setNotice] = useState<string>(location.state?.notice || '')
  const [selection, setSelection] = useState<number[]>([])
  const [panel, setPanel] = useState<'history' | 'analysis' | 'coach'>('history')
  const [analysisOpened, setAnalysisOpened] = useState(false)
  const [coachOpened, setCoachOpened] = useState(false)
  const [clock, setClock] = useState(Date.now)
  const [unknown, setUnknown] = useState<Wire['Command']>()
  const [closedConfirmed, setClosedConfirmed] = useState(false)
  const minRevision = useRef(0)
  const sequence = useRef(0)
  const accepted = useRef(0)
  const polling = useRef(true)
  const action = useAction()
  const inviteAction = useAction()
  const presence = useRef(0)
  const game = room?.game
  const own = room?.members.find(m => m.user_id === room.viewer_id)
  const allowed = room?.allowed_actions || []
  const owner = room?.viewer_id === room?.owner
  const hand = game ? sortHand(game.hand, game.level) : []
  const selected = selection.filter(id => hand.some(card => card.id === id))
  const currentTrick = game?.actions.filter(a => a.trick === game.trick) || []
  const seconds = Math.min(120, Math.max(0, Math.ceil((Number(room?.turn_deadline) * 1000 - clock) / 1000)))

  const load = useCallback(async (signal?: AbortSignal) => {
    const issued = ++sequence.current
    const next = await read(api.GET('/rooms/{rid}', { params: roomParams(rid), signal }))
    if (signal?.aborted || issued < accepted.current || next.room_id !== rid || next.state_revision < minRevision.current) return
    accepted.current = issued
    minRevision.current = next.state_revision
    setRoom(next)
    setNet('')
    setOffline(false)
    if (['complete','closed'].includes(next.status)) polling.current = false
  }, [rid])

  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    let backoff = 1000
    let inFlight = false
    async function poll() {
      if (controller.signal.aborted || !polling.current || inFlight) return
      inFlight = true
      try {
        await load(controller.signal)
        if (polling.current && Date.now() - presence.current > 10000) {
          presence.current = Date.now()
          await read(api.POST('/rooms/{rid}/presence', { params: roomParams(rid), body: { online: true }, signal: controller.signal }))
        }
        backoff = 1000
      } catch (e) {
        if (controller.signal.aborted) return
        setNet(errorText(e)); setOffline(true)
        if (e instanceof ApiError && ['not_found','unauthenticated','forbidden'].includes(e.code)) return
        if (e instanceof ApiError && e.code === 'csrf_invalid') void getSession().catch(() => {})
        backoff = Math.min(8000, backoff * 2)
      } finally {
        inFlight = false
      }
      if (!controller.signal.aborted && polling.current) timer = window.setTimeout(poll, document.hidden ? Math.max(4000, backoff) : backoff)
    }
    function focus() {
      if (document.hidden) return
      window.clearTimeout(timer)
      void poll()
    }
    // A visible tab resumes its existing room; closing one tab does not mark all tabs offline.
    void poll()
    window.addEventListener('online', focus)
    document.addEventListener('visibilitychange', focus)
    const tick = window.setInterval(() => setClock(Date.now()), 1000)
    return () => {
      controller.abort(); window.clearTimeout(timer); window.clearInterval(tick)
      window.removeEventListener('online', focus)
      document.removeEventListener('visibilitychange', focus)
    }
  }, [rid, load])

  useEffect(() => {
    setSelection([])
    setClosedConfirmed(false)
  }, [game?.round, room?.seat])

  function send(body: Wire['Command']) {
    void action.run(async () => {
      setNotice('')
      let result: Wire['Receipt']
      try {
        result = await read(api.POST('/rooms/{rid}/commands', { params, body }))
      } catch (e) {
        if (!(e instanceof ApiError) || e.code === 'internal_error' || e.code === 'internal_contract') {
          setUnknown(body)
        } else {
          setUnknown(undefined)
          if (e.code === 'csrf_invalid') await getSession()
          if (e.code === 'state_conflict') await load()
        }
        throw e
      }
      setUnknown(undefined)
      minRevision.current = Math.max(minRevision.current, result.state_revision)
      if (body.action === 'leave' || body.action === 'close') { navigate('/'); return }
      if (['play','pass','return','next'].includes(body.action)) setSelection([])
      try { await load() }
      catch (e) { setNet(errorText(e)); setOffline(true) }
    })
  }

  function command(kind: Wire['Command']['action'], extras: Partial<Wire['Command']> = {}) {
    if (!room || !allowed.includes(kind) || unknown || offline) return
    send({ ...extras, action: kind, state_revision: room.state_revision, command_id: crypto.randomUUID() })
  }

  function refreshInvite() {
    void inviteAction.run(async () => {
      const value = await read(api.POST('/rooms/{rid}/invite', { params, body: {} }))
      setInvite(value.invite)
      setNotice('新邀请已生成，旧邀请链接已失效。')
    })
  }

  async function copyInvite() {
    const url = window.location.origin + '/login#table=' + encodeURIComponent(invite)
    try { await navigator.clipboard.writeText(url); setNotice('邀桌链接已复制。') }
    catch { setNotice('可以选中并复制下方的邀桌链接。') }
  }

  const blocked = action.busy || Boolean(unknown) || offline
  return <>
    <div className="section-head page-head">
      <div><Link to="/">← 大厅</Link><h1>{room?.name || '牌桌'}</h1></div>
      {room && <span className="badge">{statusLabels[room.status]}</span>}
    </div>
    <Notice>{notice || action.error || inviteAction.error || net}</Notice>
    {unknown && <div className="panel inline"><span>上次动作的回执未收到。</span><button disabled={action.busy} onClick={() => send(unknown)}>核对上次动作</button></div>}
    {!room && !net && <p role="status">正在取得局面…</p>}
    {room?.status === 'lobby' && <section className="panel section-stack">
      <h2>入座和准备</h2><p className="muted">相对的两个席位是搭档。</p>
      <div className="seat-picker">{[0,1,2,3].map(index => {
        const member = room.members.find(m => m.seat === index)
        return <button className={index === room.seat ? 'picked' : ''} key={index}
          disabled={blocked || Boolean(member && member.user_id !== room.viewer_id)}
          onClick={() => command('seat', { seat: index as Wire['Command']['seat'] })}>
          <strong>{index + 1} 号席 · {teamName(index)}</strong>
          <span>{member ? member.name + (member.ready ? ' · 已准备' : ' · 未准备') : '空位'}</span>
        </button>
      })}</div>
      {room.members.some(m => m.seat === null) && <p className="muted">待入座：{room.members.filter(m => m.seat === null).map(m => m.name).join('、')}</p>}
      <div className="inline">
        <button disabled={blocked || !allowed.includes('ready')} onClick={() => command('ready', { enabled: !own?.ready })}>{own?.ready ? '取消准备' : '准备'}</button>
        {owner && <button className="primary" disabled={blocked || !allowed.includes('start')}
          onClick={() => command('start', { confirm_funding: room.ai === 'llm' })}>{room.ai === 'llm' ? '确认付费来源并开局' : '开局'}</button>}
        {allowed.includes('leave') && <button className="quiet" disabled={blocked} onClick={() => command('leave')}>退出牌桌</button>}
      </div>
      {room.selection && <p>本桌 AI：{room.selection.model} · 使用{room.selection.funding === 'site' ? '站点额度' : '房主个人 Key'}</p>}
      {allowed.includes('invite') && <div className="invite-box fields">
        <label>邀桌链接<input readOnly value={invite ? window.location.origin + '/login#table=' + encodeURIComponent(invite) : ''} placeholder="生成后可复制链接" onFocus={e => e.currentTarget.select()}/></label>
        <div className="inline">{invite && <button onClick={() => void copyInvite()}>复制邀请链接</button>}
          <button disabled={inviteAction.busy || offline} onClick={refreshInvite}>{invite ? '生成新邀请' : '生成邀请'}</button></div>
      </div>}
    </section>}
    {room && game && <div className="game-grid">
      <div className="section-stack">
        <section className="felt" aria-label="当前牌桌">
          <div className="felt-head"><span>第 {game.round} 局 · 第 {game.trick} 墩</span><span>级牌 <b>{rank(game.level)}</b></span></div>
          <div className="table-layout">
            {[2,3,1,0].map(offset => {
              const seat = ((room.seat ?? 0) + offset) % 4
              const member = room.members.find(m => m.seat === seat)
              const count = seat === room.seat ? hand.length : game.other_hand_sizes[String(seat)]
              return <div className={'table-seat seat-' + offset + (game.current_player === seat && room.status === 'active' ? ' current' : '')} key={seat}>
                <span>{seatLabels[offset]}</span>
                <strong>{member?.name ?? 'AI'}</strong>
                <small>{game.finished.includes(seat as Wire['PlayerSnapshot']['player_id']) ? '已走完' : count + ' 张'}
                  {member?.auto ? ' · 托管' : member && !member.online ? ' · 离线' : ''}</small>
              </div>
            })}
            <div className="table-center">
              {game.table.combo ? <><span className="eyebrow">{combos[game.table.combo.type] || game.table.combo.type}</span><Cards ids={game.table.combo.cards} level={game.level} compact={false}/></> :
                <span className="muted">{room.status === 'tribute' ? '正在进贡 / 还贡' : room.status === 'paused' ? '牌桌暂停' : '等待领出'}</span>}
              {room.status === 'active' && <small><span role="status">{game.current_player === room.seat ? '轮到你' : room.thinking ? '正在决策' : '等待其他玩家'}</span> · {seconds} 秒</small>}
            </div>
          </div>
        </section>
        <section className="panel hand-panel" aria-label="我的手牌">
          <div className="section-head"><h2>我的手牌 <small>{hand.length} 张</small></h2>{selected.length > 0 && <button className="quiet" onClick={() => setSelection([])}>清除选择</button>}</div>
          <div className="hand">{hand.map(card => <PlayingCard id={card.id} key={card.id} level={game.level} selected={selected.includes(card.id)}
            disabled={blocked || (allowed.includes('return') && !game.pending_returns.some(exchange => Array.isArray(exchange.legal_ids) && exchange.legal_ids.includes(card.id)))}
            choose={() => setSelection(old => old.includes(card.id) ? old.filter(id => id !== card.id) : allowed.includes('return') ? [card.id] : [...old,card.id])}/>)}</div>
          {!hand.length && <p className="muted">本局你的手牌已出完。</p>}
          <div className="hand-actions inline">
            {allowed.includes('return') ? <button className="primary" disabled={blocked || selected.length !== 1} onClick={() => command('return', { card_id: selected[0] })}>还贡</button> : <>
              <button className="primary" disabled={blocked || !allowed.includes('play') || !selected.length} onClick={() => command('play', { card_ids: selected })}>出牌{selected.length ? ' ' + selected.length + ' 张' : ''}</button>
              <button disabled={blocked || !allowed.includes('pass')} onClick={() => command('pass')}>过牌</button>
            </>}
            {allowed.includes('auto') && <button className="quiet" disabled={blocked} onClick={() => command('auto', { enabled: !own?.auto })}>{own?.auto ? '接回牌桌' : '开启托管'}</button>}
          </div>
        </section>
        {room.status === 'paused' && <section className="panel inline"><p>{pauseLabels[room.pause_reason || ''] || '牌桌暂时不可操作。'}</p>
          {allowed.includes('resume') && <button className="primary" disabled={blocked} onClick={() => command('resume')}>恢复牌桌</button>}</section>}
        {game.round_over && <section className="panel section-stack">
          <h2>{room.status === 'complete' ? '整场结束' : '本局结算'}</h2>
          <p>队伍等级：{rank(game.levels[0])} / {rank(game.levels[1])}。{game.winner != null && (game.winner === (room.seat ?? 0) % 2 ? '你的队伍获胜。' : '对方队伍获胜。')}</p>
          <div className="inline"><Link className="button" to={'/replays?room=' + rid}>复盘本桌</Link>
            {allowed.includes('next') && <button className="primary" disabled={blocked} onClick={() => command('next')}>开始下一局</button>}</div>
        </section>}
      </div>
      <aside className="panel game-sidebar">
        <div className="tabs" aria-label="牌桌信息">
          <button aria-pressed={panel === 'history'} onClick={() => setPanel('history')}>牌谱</button>
          <button aria-pressed={panel === 'analysis'} disabled={!hand.length && !analysisOpened} onClick={() => { setPanel('analysis'); setAnalysisOpened(true) }}>局面分析</button>
          <button aria-pressed={panel === 'coach'} disabled={!hand.length && !coachOpened} onClick={() => { setPanel('coach'); setCoachOpened(true) }}>教练</button>
        </div>
        <div hidden={panel !== 'history'}>
          <h3>本墩行动</h3>
          {!currentTrick.length && <p className="muted">本墩还没有行动。</p>}
          <ol className="play-log">{currentTrick.map(a => <li key={a.seq}><b>{seatLabels[(a.player - (room.seat ?? 0) + 4) % 4]}</b>
            {a.type === 'pass' ? <span>过牌</span> : <Cards ids={a.cards} level={game.level}/>}</li>)}</ol>
          <details><summary>本局全部行动（{game.actions.length}）</summary>
            <ol className="play-log">{game.actions.map(a => <li key={a.seq}>第 {a.trick} 墩 · {seatLabels[(a.player - (room.seat ?? 0) + 4) % 4]} {a.type === 'pass' ? '过牌' : <Cards ids={a.cards} level={game.level}/>}</li>)}</ol>
          </details>
          {game.tribute.length > 0 && <details><summary>进贡记录</summary><ul className="plain">{game.tribute.map((t, index) => <li key={index}>第 {String(t.round)} 局 · {t.anti_tribute ? '抗贡' : Array.isArray(t.exchanges) ? t.exchanges.map(ex => ex && typeof ex === 'object' && !Array.isArray(ex) ? (Number(ex.payer) + 1) + ' → ' + (Number(ex.receiver) + 1) + ' 号席 ' + (ex.paid ?? '') + (ex.returned ? ' / 还 ' + ex.returned : '') : '').join('、') || '无需进贡' : '进贡'}</li>)}</ul></details>}
          <RoomMetrics metrics={room.metrics}/>
        </div>
        {analysisOpened && <div hidden={panel !== 'analysis'}><RoomAnalysis room={room} onSelect={setSelection}/></div>}
        {coachOpened && <div hidden={panel !== 'coach'}><Coach origin={{source: 'room', room_id: rid}} revision={room.state_revision}/></div>}
      </aside>
    </div>}
    {allowed.includes('close') && <div className="inline room-footer">
      <button className="quiet" disabled={blocked} onClick={() => setClosedConfirmed(true)}>结束牌桌</button>
      {closedConfirmed && <><span>确认结束这张牌桌？</span><button className="danger" disabled={blocked} onClick={() => command('close')}>确认结束</button><button className="quiet" onClick={() => setClosedConfirmed(false)}>取消</button></>}
    </div>}
  </>
}

function RoomMetrics({ metrics }: { metrics: Wire['Room']['metrics'] }) {
  const relevant = metrics.filter(m => m.model || m.fallback || m.cache_hit)
  if (!relevant.length) return null
  return <details><summary>近期 AI 决策</summary><ul className="plain">
    {relevant.map((m, index) => <li key={String(m.task_id || index)}>
      <strong>{Number(m.player_id) + 1} 号席</strong><br/><DecisionStats metrics={m}/>
    </li>)}
  </ul></details>
}

function RoomAnalysis({ room, onSelect }: { room: Wire['Room']; onSelect: (ids: number[]) => void }) {
  const work = useTask()
  const [kind, setKind] = useState<'mc' | 'blind' | 'llm'>('mc')
  const [profiles, setProfiles] = useState<Wire['PublicProfiles']['profiles']>({})
  const [selection, setSelection] = useState<Selection | null>(null)
  const [revision, setRevision] = useState<number>()
  const result = work.task?.result?.type === 'analysis' ? work.task.result.value : undefined
  const stale = revision !== undefined && revision !== room.state_revision
  useEffect(() => {
    const controller = new AbortController()
    modelOptions(controller.signal).then(value => {
      setProfiles(value.profiles); setSelection(value.selection)
    }).catch(() => {})
    return () => controller.abort()
  }, [])
  return <div className="section-stack">
    <h3>候选出牌</h3>
    <label>分析方式<select value={kind} onChange={e => setKind(e.target.value as typeof kind)}>
      <option value="mc">MC-fast 模拟</option><option value="blind">启发式</option><option value="llm">大模型</option></select></label>
    {kind === 'llm' && <Support profiles={profiles} value={selection} onChange={setSelection}/>}
    <button disabled={work.pending || !room.game?.hand.length || (kind === 'llm' && !selection)} onClick={() => {
      setRevision(room.state_revision)
      void work.run(() => read(api.POST('/rooms/{rid}/analyze', { params: roomParams(room.room_id),
        body: { kind, selection: kind === 'llm' ? selection : undefined, state_revision: room.state_revision } })))
    }}>分析此局面</button>
    <TaskStatus work={work}/>
    {stale && <Notice>局面已变化，这是旧局面的分析。</Notice>}
    {result && <><p className="muted">{result.model_name} · {result.pass_chosen ? '建议过牌' : '候选比较'}</p><DecisionStats metrics={result.metrics}/>
      <Candidates entries={result.candidates} level={room.game?.level} onSelect={!stale && room.allowed_actions?.includes('play') ? onSelect : undefined}/></>}
  </div>
}
