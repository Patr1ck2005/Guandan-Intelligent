import { useEffect, useRef, useState } from 'react'
import { api, errorText, modelOptions, read, type Selection, type Wire } from './api'
import { Candidates, Notice, Support } from './ui'
import { TaskStatus, useTask } from './tasks'

type Origin = { source: 'room'; room_id: string } | { source: 'arena'; sim_id: string; perspective: Wire['CoachCreate']['perspective'] }

export function Coach({ origin, revision }: { origin: Origin; revision: number }) {
  const preparation = useTask()
  const message = useTask()
  const [profiles, setProfiles] = useState<Wire['PublicProfiles']['profiles']>()
  const [selection, setSelection] = useState<Selection | null>(null)
  const [error, setError] = useState('')
  const [question, setQuestion] = useState('')
  const [thread, setThread] = useState<{ question: string; answer: Wire['CoachAnswer'] }[]>([])
  const draft = useRef<Wire['CoachMessage'] | undefined>(undefined)
  const snapshot = preparation.task?.result?.type === 'coach_snapshot' ? preparation.task.result.value : undefined
  const answer = message.task?.result?.type === 'coach_answer' ? message.task.result.value : undefined
  const last = thread.at(-1)?.answer
  const stale = snapshot && (snapshot.state_revision !== revision || last?.stale)

  useEffect(() => {
    const controller = new AbortController()
    modelOptions(controller.signal).then(value => {
      setSelection(value.selection)
      setProfiles(value.profiles)
    }).catch(e => { if (!controller.signal.aborted) setError(errorText(e)) })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (!answer || !draft.current || answer.session_id !== snapshot?.session_id) return
    const text = draft.current.question
    setThread(old => old.some(entry => entry.answer.task_id === answer.task_id) ? old : [...old, { question: text, answer }])
    draft.current = undefined
    setQuestion('')
  }, [answer, snapshot?.session_id])

  function prepare() {
    if (!selection) return
    message.reset(); draft.current = undefined; setThread([]); setQuestion('')
    void preparation.run(() => read(api.POST('/coach/sessions', { body: { ...origin, selection, state_revision: revision } })))
  }

  function ask() {
    if (!snapshot || !question.trim()) return
    const text = question.trim()
    const old = draft.current
    const body = old && old.question === text && !message.id ? old : {
      question: text, message_id: crypto.randomUUID(),
      session_revision: last?.session_revision ?? snapshot.session_revision,
    }
    draft.current = body
    void message.run(() => read(api.POST('/coach/sessions/{sid}/messages', { params: { path: { sid: snapshot.session_id } }, body })))
  }

  return <div className="coach section-stack">
    <Notice>{error}</Notice>
    {!snapshot && profiles && <Support profiles={profiles} value={selection} onChange={setSelection}/>}
    {(!snapshot || stale) && <button disabled={!selection || preparation.pending || message.pending} onClick={prepare}>{stale ? '分析最新局面' : '冻结此局面'}</button>}
    <TaskStatus work={preparation}/>
    {snapshot && <>
      <div className="inline"><strong>教学快照 · 第 {snapshot.snapshot.round} 局，第 {snapshot.snapshot.trick} 墩</strong>
        {stale && <span className="badge warn">局面已变化，以下仍讨论原快照</span>}</div>
      <details><summary>查看算法候选</summary><Candidates entries={snapshot.evidence} level={snapshot.snapshot.level}/></details>
      {thread.map(({ question: text, answer: result }) => <article className="answer" key={result.task_id}>
        <h4>{text}</h4><small className="badge">模型生成解释</small><p>{result.answer}</p>
        <small>{result.model || result.provider} · {result.elapsed_ms == null ? '延迟未知' : Math.round(result.elapsed_ms) + ' ms'} · {String(result.usage?.total_tokens ?? '用量未知')} · {result.cost_usd == null ? '费用未知' : 'US$ ' + result.cost_usd}</small>
        {result.candidate_ids.length > 0 && <Candidates entries={snapshot.evidence.filter(candidate => result.candidate_ids.includes(candidate.id))} level={snapshot.snapshot.level}/>}
      </article>)}
      <form className="fields" onSubmit={event => { event.preventDefault(); ask() }}>
        <label>{thread.length ? '继续追问这个局面' : '你想问什么？'}<textarea value={question} onChange={event => setQuestion(event.target.value)} disabled={message.pending} maxLength={4000} placeholder="例如：现在应该主动领出，还是把机会留给搭档？"/></label>
        <button className="primary" disabled={!question.trim() || message.pending}>{message.error && !message.id ? '用原请求重试' : '提问'}</button>
      </form>
      <TaskStatus work={message}/>
    </>}
  </div>
}
