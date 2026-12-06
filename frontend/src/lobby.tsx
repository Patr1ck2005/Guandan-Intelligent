import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api, errorText, modelOptions, read, roomParams, type Selection, type Wire } from './api'
import { Notice, statusLabels, Support, useAction } from './ui'

export function Lobby() {
  const action = useAction()
  const navigate = useNavigate()
  const location = useLocation()
  const [rooms, setRooms] = useState<Wire['RoomSummary'][]>()
  const [profiles, setProfiles] = useState<Wire['PublicProfiles']['profiles']>({})
  const [selection, setSelection] = useState<Selection | null>(null)
  const [error, setError] = useState('')
  const [create, setCreate] = useState(false)
  const [ai, setAi] = useState<Wire['Room']['ai']>('mc')
  const [name, setName] = useState('')
  const [token, setToken] = useState(() => new URLSearchParams(location.hash.slice(1)).get('table') || '')
  const [join, setJoin] = useState(Boolean(token))

  useEffect(() => {
    const controller = new AbortController()
    async function refresh() {
      try {
        setRooms((await read(api.GET('/rooms', { signal: controller.signal }))).rooms)
        setError('')
      } catch(e) { if (!controller.signal.aborted) setError(errorText(e)) }
    }
    void refresh()
    void modelOptions(controller.signal).then(value => {
      setProfiles(value.profiles); setSelection(value.selection)
    }).catch(e => { if (!controller.signal.aborted) setError(errorText(e)) })
    const timer = window.setInterval(refresh, 12000)
    return () => { controller.abort(); clearInterval(timer) }
  }, [])

  function makeRoom(mode: 'practice' | 'friends', fast = false) {
    void action.run(async () => {
      const configured = fast ? 'mc' : ai
      const room = await read(api.POST('/rooms', { body: { mode, ai: configured,
        name: fast ? '独立练习' : name.trim() || (mode === 'friends' ? '好友牌桌' : '独立练习'),
        selection: configured === 'llm' ? selection : undefined,
      } }))
      const rid = room.room_id
      if (fast) {
        try {
          const state = await read(api.GET('/rooms/{rid}', { params: roomParams(rid) }))
          const ready = await read(api.POST('/rooms/{rid}/commands', { params: roomParams(rid),
            body: { action: 'ready', enabled: true, command_id: crypto.randomUUID(), state_revision: state.state_revision } }))
          await read(api.POST('/rooms/{rid}/commands', { params: roomParams(rid),
            body: { action: 'start', command_id: crypto.randomUUID(), state_revision: ready.state_revision } }))
        } catch (e) {
          navigate('/rooms/' + rid, { state: { notice: errorText(e) } })
          return
        }
      }
      navigate('/rooms/' + rid, { state: { invite: mode === 'friends' ? room.invite : '' } })
    })
  }

  return <>
    <section className="lobby-hero">
      <div><p className="eyebrow">四人两队 · 掼蛋</p><h1>今天，打哪一桌？</h1><p>和朋友搭档，或者自己练几手。</p></div>
      <div className="hero-cards" aria-hidden="true"><span>♦</span><span>♣</span><span>♥</span><span>♠</span></div>
    </section>
    <Notice>{action.error || error}</Notice>
    <div className="mode-grid">
      <section className="panel mode"><span className="mode-icon">♠</span><h2>独立练习</h2><p>和三位算法玩家开一桌，随时暂停回来再打。</p>
        <button className="primary" disabled={action.busy} onClick={() => makeRoom('practice', true)}>开始练习</button>
      </section>
      <section className="panel mode"><span className="mode-icon red">♥</span><h2>好友同桌</h2><p>邀请朋友入座，空位由 AI 补齐。</p>
        <div className="inline"><button className="primary" onClick={() => { setCreate(true); setJoin(false) }}>创建牌桌</button>
          <button onClick={() => { setJoin(true); setCreate(false) }}>加入牌桌</button></div>
      </section>
    </div>
    {join && <form className="panel fields" onSubmit={event => {
      event.preventDefault()
      void action.run(async () => {
        const result = await read(api.POST('/rooms/join', { body: { token: token.trim() } }))
        navigate('/rooms/' + result.room_id, { replace: true })
      })
    }}><h2>加入好友桌</h2><label>牌桌邀请码<input autoComplete="off" value={token} onChange={e => setToken(e.target.value)} required/></label>
      <button className="primary" disabled={action.busy}>加入</button></form>}
    {create && <section className="panel fields">
      <h2>配置新桌</h2>
      <label>牌桌名称<input value={name} maxLength={40} onChange={e => setName(e.target.value)} placeholder="好友牌桌"/></label>
      <label>AI 补位<select value={ai} onChange={e => setAi(e.target.value as typeof ai)}><option value="mc">MC-fast</option><option value="blind">启发式</option><option value="llm">大模型</option></select></label>
      {ai === 'llm' && <Support profiles={profiles} value={selection} onChange={setSelection}/>}
      <div className="inline"><button className="primary" disabled={action.busy || (ai === 'llm' && !selection)} onClick={() => makeRoom('friends')}>创建好友桌</button>
        <button disabled={action.busy || (ai === 'llm' && !selection)} onClick={() => makeRoom('practice')}>创建独立练习</button></div>
    </section>}
    <section className="panel room-list">
      <div className="section-head"><h2>我的牌桌</h2><Link to="/replays">查看已完成对局</Link></div>
      {!rooms ? <p className="muted">正在读取牌桌…</p> : !rooms.length ? <p className="muted">还没有牌桌，开一桌试试。</p> :
        <ul>{rooms.map(room => <li key={room.room_id}><Link to={'/rooms/' + room.room_id}><strong>{room.name}</strong><span>{statusLabels[room.status] || room.status} · {room.players} 人</span><span aria-hidden="true">→</span></Link></li>)}</ul>}
    </section>
  </>
}
