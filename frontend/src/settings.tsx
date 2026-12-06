import { useCallback, useEffect, useState } from 'react'
import { api, errorText, read, type Selection, type Wire } from './api'
import { Notice, Support, useAction } from './ui'

export function Settings() {
  const action = useAction()
  const [profiles, setProfiles] = useState<Wire['PublicProfiles']['profiles']>()
  const [selection, setSelection] = useState<Selection | null>(null)
  const [usage, setUsage] = useState<Wire['Usage']>()
  const [keys, setKeys] = useState<Wire['CredentialSummary'][]>([])
  const [profile, setProfile] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirm, setConfirm] = useState(false)

  const refreshPrivate = useCallback(async (signal?: AbortSignal) => {
    const [stats, credentials] = await Promise.all([read(api.GET('/usage', { signal })), read(api.GET('/credentials', { signal }))])
    if (!signal?.aborted) { setUsage(stats); setKeys(credentials.credentials) }
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    Promise.all([read(api.GET('/llm/profiles', { signal })), read(api.GET('/preferences', { signal })), refreshPrivate(signal)])
      .then(([menu, defaults]) => {
        if (!signal.aborted) { setProfiles(menu.profiles); setSelection(defaults.selection) }
      }).catch(e => { if (!signal.aborted) setError(errorText(e)) })
    return () => controller.abort()
  }, [refreshPrivate])

  const hasKey = keys.some(key => key.profile === profile)
  return <section className="section-stack">
    <div className="page-head"><h1>个人设置</h1><p>管理模型默认值、个人 Key 和调用用量。</p></div>
    <Notice>{action.error || error || notice}</Notice>
    <div className="mode-grid">
      <section className="panel section-stack">
        <h2>模型默认值</h2>
        {profiles ? <Support profiles={profiles} value={selection} onChange={setSelection}/> : <p className="muted">正在读取模型…</p>}
        <button className="primary" disabled={action.busy || !selection} onClick={() => {
          if (!selection) return
          void action.run(async () => {
            setNotice('')
            setSelection((await read(api.POST('/preferences', { body: selection }))).selection)
            setNotice('已保存模型默认值。')
          })
        }}>保存默认值</button>
      </section>
      <form className="panel fields" onSubmit={event => {
        event.preventDefault()
        const input = event.currentTarget.elements.namedItem('key') as HTMLInputElement
        const secret = input.value.trim()
        input.value = ''
        void action.run(async () => {
          setNotice('')
          await read(api.PUT('/credentials/{profile}', { params: { path: { profile } }, body: { api_key: secret } }))
          setNotice('个人 Key 已保存。')
          await refreshPrivate()
        })
      }}>
        <h2>个人 API Key</h2>
        <label>Key 所属服务<select value={profile} onChange={e => { setProfile(e.target.value); setConfirm(false) }}>
          <option value="">请选择</option>{Object.entries(profiles || {}).map(([id, value]) => <option value={id} key={id}>{value.label}</option>)}
        </select></label>
        <label>新 Key<input key={profile} name="key" type="password" autoComplete="off" required minLength={8} maxLength={4096}/></label>
        {profile && <p className="muted">{hasKey ? '已保存 Key，可以替换或撤销。' : '此服务没有个人 Key。'}</p>}
        <div className="inline"><button className="primary" disabled={action.busy || !profile}>{hasKey ? '替换 Key' : '保存 Key'}</button>
          {hasKey && !confirm && <button type="button" onClick={() => setConfirm(true)}>撤销</button>}
          {hasKey && confirm && <button className="danger" type="button" disabled={action.busy} onClick={() => void action.run(async () => {
            setNotice('')
            await read(api.DELETE('/credentials/{profile}', { params: { path: { profile } } }))
            setConfirm(false); setNotice('个人 Key 已撤销。'); await refreshPrivate()
          })}>确认撤销</button>}
        </div>
      </form>
    </div>
    <section className="panel section-stack">
      <div className="section-head"><h2>调用用量</h2><button disabled={action.busy} onClick={() => void action.run(refreshPrivate)}>刷新用量</button></div>
      {!usage ? <p className="muted">正在读取用量…</p> : <>
        <div className="stat-grid">
          <div><b>{usage.site_remaining}</b><small>今日站点额度余量</small></div>
          <div><b>{usage.per_user_limit}</b><small>每人每日上限</small></div>
          <div><b>{usage.cost_usd == null ? '未知' : 'US$ ' + usage.cost_usd}</b><small>可核实费用</small></div>
        </div>
        <small className="muted">{usage.day} · {usage.timezone} · 全站每日上限 {usage.site_limit}</small>
        {!usage.calls.length ? <p>暂无调用记录。</p> : <div className="table-scroll"><table>
          <thead><tr><th>模型</th><th>来源</th><th>状态</th><th>用量</th><th>开始时间</th></tr></thead>
          <tbody>{usage.calls.map((call, i) => <tr key={call.task_id + '/' + i}>
            <td>{call.model}</td><td>{call.source === 'site' ? '站点' : '个人'}</td>
            <td>{{ started: '进行中', complete: '完成', failed: '失败', interrupted: '中断' }[call.status]}</td>
            <td>{String(call.usage?.total_tokens ?? '未知')}</td><td>{new Date(call.started * 1000).toLocaleString('zh-CN')}</td>
          </tr>)}</tbody></table></div>}
      </>}
    </section>
  </section>
}

export function Admin() {
  const action = useAction()
  const [accounts, setAccounts] = useState<Wire['AdminUser'][]>([])
  const [profiles, setProfiles] = useState<Wire['ProfileList']['profiles']>({})
  const [token, setToken] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [account, setAccount] = useState('')
  const [profile, setProfile] = useState('')
  const selected = accounts.find(user => user.id === account)
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    Promise.all([read(api.GET('/admin/users', { signal })), read(api.GET('/admin/profiles', { signal }))])
      .then(([users, menu]) => { if (!signal.aborted) { setAccounts(users.users); setProfiles(menu.profiles) } })
      .catch(e => { if (!signal.aborted) setError(errorText(e)) })
    return () => controller.abort()
  }, [])
  const draft = profiles[profile]
  return <section className="section-stack">
    <div className="page-head"><h1>站点管理</h1><p>邀请玩家、处理账号和模型服务配置。</p></div>
    <Notice>{action.error || error || notice}</Notice>
    <div className="mode-grid">
      <form className="panel fields" onSubmit={event => {
        event.preventDefault()
        const role = new FormData(event.currentTarget).get('role') === 'admin' ? 'admin' : 'user'
        void action.run(async () => {
          setNotice('')
          setToken((await read(api.POST('/admin/invites', { body: { role } }))).token)
        })
      }}>
        <h2>账号邀请</h2><label>角色<select name="role"><option value="user">普通玩家</option><option value="admin">管理员</option></select></label>
        <button className="primary" disabled={action.busy}>生成一次性邀请</button>
        {token && <label>一次性邀请码<input readOnly value={token} onFocus={event => event.currentTarget.select()}/></label>}
      </form>
      <form className="panel fields" onSubmit={event => {
        event.preventDefault()
        if (!selected) return
        const field = event.currentTarget.elements.namedItem('password') as HTMLInputElement
        const password = field.value
        field.value = ''
        void action.run(async () => {
          setNotice('')
          await read(api.POST('/admin/users/{uid}', { params: { path: { uid: selected.id } }, body: { password } }))
          setNotice('密码已重置，旧会话已失效。')
        })
      }}>
        <h2>用户账号</h2><label>选择账号<select value={account} onChange={e => setAccount(e.target.value)}>
          <option value="">请选择</option>{accounts.map(p => <option key={p.id} value={p.id}>{p.name} · {p.role === 'admin' ? '管理员' : '普通玩家'} · {p.active ? '启用' : '停用'}</option>)}</select></label>
        <label>新密码<input type="password" name="password" required minLength={12} maxLength={200} autoComplete="new-password"/></label>
        <div className="inline"><button disabled={action.busy || !selected}>重置密码</button>
          {selected && <button type="button" className={selected.active ? 'danger' : 'primary'} disabled={action.busy} onClick={() => {
            if (!window.confirm((selected.active ? '停用' : '恢复') + '账号 ' + selected.name + '？')) return
            void action.run(async () => {
              setNotice('')
              await read(api.POST('/admin/users/{uid}', { params: { path: { uid: selected.id } }, body: { active: !selected.active } }))
              setAccounts((await read(api.GET('/admin/users'))).users); setNotice('账号状态已更新。')
            })
          }}>{selected.active ? '停用账号' : '恢复账号'}</button>}
        </div>
      </form>
    </div>
    <form className="panel fields" key={profile} onSubmit={event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      const id = String(fields.get('id')).trim()
      const provider = fields.get('provider')
      const value: Wire['Provider'] = {
        label: String(fields.get('label')).trim(), provider: provider === 'bai' || provider === 'deepseek' ? provider : 'custom',
        api_base_url: String(fields.get('address')).trim(), api_key_env: String(fields.get('environment')).trim(),
        models: String(fields.get('models')).split(/[\n,，]/).map(model => model.trim()).filter(Boolean),
      }
      void action.run(async () => {
        setNotice('')
        setProfiles((await read(api.POST('/admin/profiles', { body: { ...profiles, [id]: value } }))).profiles)
        setProfile(id); setNotice('模型目录已保存。')
      })
    }}>
      <h2>模型服务</h2>
      <label>选择配置<select value={profile} onChange={e => setProfile(e.target.value)}><option value="">新增配置</option>
        {Object.entries(profiles).map(([id, value]) => <option value={id} key={id}>{value.label}</option>)}</select></label>
      <div className="fields model-fields">
        <label>配置标识<input name="id" readOnly={Boolean(profile)} required defaultValue={profile}/></label>
        <label>显示名称<input name="label" required defaultValue={draft?.label}/></label>
        <label>兼容类型<select name="provider" defaultValue={draft?.provider || 'custom'}><option value="custom">自定义</option><option value="bai">B.AI</option><option value="deepseek">DeepSeek</option></select></label>
        <label>服务基础地址<input name="address" type="url" required defaultValue={draft?.api_base_url}/></label>
        <label>站点密钥环境变量名<input name="environment" required defaultValue={draft?.api_key_env}/></label>
        <label>模型白名单（每行一个）<textarea name="models" required defaultValue={draft?.models.join('\n')}/></label>
      </div>
      <div className="inline"><button className="primary" disabled={action.busy}>保存模型配置</button>
        {draft && <button className="danger" type="button" disabled={action.busy} onClick={() => {
          if (!window.confirm('从可用目录移除 ' + draft.label + '？')) return
          const next = { ...profiles }; delete next[profile]
          void action.run(async () => {
            setProfiles((await read(api.POST('/admin/profiles', { body: next }))).profiles)
            setProfile(''); setNotice('模型配置已移除。')
          })
        }}>移除配置</button>}
      </div>
    </form>
  </section>
}
