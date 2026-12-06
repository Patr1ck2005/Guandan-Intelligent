import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { acceptSession, api, demo, errorText, getSession, read, type User, type Wire } from './api'
import { Notice, useAction } from './ui'
import { Lobby } from './lobby'
import { RoomPage } from './room'
import { ReplayPage } from './replay'
import { Arena } from './arena'
import { Admin, Settings } from './settings'
import { EvalLab } from './evaluation'
import './style.css'

function SignIn({ onUser }: { onUser: (user: User | null) => void }) {
  const action = useAction()
  const navigate = useNavigate()
  const [redeem, setRedeem] = useState(false)
  const [token, setToken] = useState('')
  const join = new URLSearchParams(location.hash.slice(1)).get('table')
  const submit: React.FormEventHandler<HTMLFormElement> = event => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const body = { name: String(form.get('name')).trim(), password: String(form.get('password')) }
    void action.run(async () => {
      const result = await read(redeem ? api.POST('/redeem', { body: { ...body, token: token.trim() } }) : api.POST('/login', { body }))
      onUser(acceptSession(result))
      navigate(join ? '/#table=' + encodeURIComponent(join) : '/', { replace: true })
    })
  }
  return <section className="auth-grid">
    <div className="auth-art">
      <span className="brand-mark" aria-hidden="true">♠</span>
      <p className="eyebrow">四人两队 · 掼蛋</p>
      <h1>坐下，<br/>打一局。</h1>
      <p>和朋友搭档，也可以自己练。每一手牌都能回头细看。</p>
      <div className="auth-cards" aria-hidden="true"><span>♥<b>A</b></span><span>♠<b>A</b></span></div>
    </div>
    <form className="panel auth-form" onSubmit={submit}>
      <h2>{redeem ? '兑换账号邀请' : '登录牌桌'}</h2>
      {join && <p className="muted">登录后即可加入好友桌。</p>}
      {redeem && <label>账号邀请码<input value={token} onChange={e => setToken(e.target.value)} autoComplete="off" required minLength={8} maxLength={128}/></label>}
      <label>用户名<input name="name" required minLength={2} maxLength={32} autoComplete="username"/></label>
      <label>密码<input name="password" type="password" required minLength={redeem ? 12 : 1} maxLength={200} autoComplete={redeem ? 'new-password' : 'current-password'}/></label>
      <Notice>{action.error}</Notice>
      <button className="primary" disabled={action.busy}>{redeem ? '创建账号' : '登录'}</button>
      <button className="quiet" type="button" onClick={() => setRedeem(!redeem)}>{redeem ? '已有账号，返回登录' : '有邀请码？兑换账号'}</button>
    </form>
  </section>
}

function Product() {
  const [user, setUser] = useState<User | null>()
  const [catalog, setCatalog] = useState<Wire['Catalog']>()
  const [failure, setFailure] = useState('')
  const [attempt, retry] = useState(0)
  const action = useAction()
  const navigate = useNavigate()
  const path = useLocation()
  const inRoom = Boolean(user) && path.pathname.startsWith('/rooms/')
  useEffect(() => {
    let live = true
    getSession().then(value => { if (live) { setUser(value); setFailure('') } })
      .catch(e => { if (live) setFailure(errorText(e)) })
    function expire() {
      setUser(undefined)
      setCatalog(undefined)
      void getSession().then(value => { if (live) setUser(value) }).catch(e => {
        if (live) { setUser(null); setFailure(errorText(e)) }
      })
    }
    window.addEventListener('session-expired', expire)
    return () => { live = false; window.removeEventListener('session-expired', expire) }
  }, [attempt])
  useEffect(() => {
    if (!user) return
    const controller = new AbortController()
    read(api.GET('/catalog', { signal: controller.signal })).then(setCatalog)
      .catch(e => { if (!controller.signal.aborted) setFailure(errorText(e)) })
    return () => controller.abort()
  }, [user, attempt])
  async function signOut() {
    await action.run(async () => {
      await read(api.POST('/logout', { body: {} }))
      setUser(await getSession())
      setCatalog(undefined)
      navigate('/login')
    })
  }
  return <>
    <a href="#main" className="skip-link">跳到主要内容</a>
    <header className={inRoom ? 'topbar table-topbar' : 'topbar'}>
      <Link to={user ? '/' : '/login'} className="brand"><span aria-hidden="true">{inRoom ? '←' : '♠'}</span> {inRoom ? '大厅' : '掼蛋牌桌'}</Link>
      {user && <><nav aria-label="主要导航">
        {!inRoom && <NavLink to="/" end>大厅</NavLink>}<NavLink to="/replays">复盘</NavLink><NavLink to="/arena">竞技场</NavLink>
        {user.role === 'admin' && <><NavLink to="/eval">评测</NavLink><NavLink to="/admin">管理</NavLink></>}
        <NavLink to="/settings">设置</NavLink>
      </nav><div className="account"><span>{user.name}</span><button className="quiet" onClick={() => void signOut()} disabled={action.busy}>退出</button></div></>}
    </header>
    <main id="main" className={inRoom ? 'shell room-shell' : 'shell'}>
      {demo && <Notice>合成样例预览</Notice>}
      <Notice>{action.error}</Notice>
      {failure && <div className="inline"><Notice>{failure}</Notice><button onClick={() => retry(attempt + 1)}>重试连接</button></div>}
      {user === undefined ? (!failure && <p role="status">正在连接牌桌…</p>) : !user ?
        path.pathname !== '/login' ? <Navigate to={'/login' + path.hash} replace/> : <SignIn onUser={setUser}/> :
        <Routes>
          <Route path="/" element={<Lobby/>}/>
          <Route path="/login" element={<Navigate to={'/' + path.hash} replace/>}/>
          <Route path="/rooms/:rid" element={<RoomPage/>}/>
          <Route path="/game" element={<OldRoomLink/>}/>
          <Route path="/replays" element={<ReplayPage/>}/>
          <Route path="/arena" element={<Arena catalog={catalog}/>}/>
          <Route path="/settings" element={<Settings/>}/>
          <Route path="/eval" element={user.role === 'admin' ? <EvalLab catalog={catalog}/> : <Navigate to="/" replace/>}/>
          <Route path="/admin" element={user.role === 'admin' ? <Admin/> : <Navigate to="/" replace/>}/>
          <Route path="*" element={<section className="panel"><h1>页面不存在</h1><Link to="/">返回大厅</Link></section>}/>
        </Routes>}
    </main>
  </>
}

function OldRoomLink() {
  const rid = new URLSearchParams(useLocation().search).get('room')
  return <Navigate to={rid ? '/rooms/' + encodeURIComponent(rid) : '/'} replace/>
}

createRoot(document.getElementById('root')!).render(<BrowserRouter><Product/></BrowserRouter>)
