import { useCallback, useEffect, useRef, useState } from 'react'
import { api, errorText, read, taskParams, terminal, type Wire } from './api'

const states = {
  queued: '排队中', running: '正在计算', complete: '完成', failed: '失败',
  cancelled: '已取消', interrupted: '已中断',
}

export function useTask() {
  const [id, setId] = useState('')
  const [task, setTask] = useState<Wire['Task']>()
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [pending, setPending] = useState(false)
  const busy = useRef(false)
  const generation = useRef(0)
  const launched = useRef('')

  const reset = useCallback(() => {
    generation.current++
    launched.current = ''
    busy.current = false
    setId('')
    setTask(undefined)
    setError('')
    setSubmitting(false)
    setCancelling(false)
    setPending(false)
  }, [])

  const run = useCallback(async (create: () => Promise<{ task_id: string }>) => {
    if (busy.current) return
    busy.current = true
    const version = ++generation.current
    launched.current = ''
    setTask(undefined)
    setId('')
    setError('')
    setSubmitting(true)
    setPending(true)
    try {
      const accepted = await create()
      if (version === generation.current) { launched.current = accepted.task_id; setId(accepted.task_id) }
    } catch (e) {
      if (version === generation.current) { setError(errorText(e)); busy.current = false; setPending(false) }
    } finally {
      if (version === generation.current) setSubmitting(false)
    }
  }, [])

  useEffect(() => {
    if (!id) return
    const controller = new AbortController()
    let timer: number | undefined
    let failures = 0
    async function poll() {
      if (controller.signal.aborted || launched.current !== id) return
      try {
        const value = await read(api.GET('/tasks/{tid}', { params: taskParams(id), signal: controller.signal }))
        if (controller.signal.aborted || launched.current !== id) return
        setTask(value)
        setError('')
        failures = 0
        if (terminal(value.status)) { busy.current = false; setPending(false); return }
      } catch (e) {
        if (controller.signal.aborted || launched.current !== id) return
        setError(errorText(e))
        if (e instanceof Error && 'code' in e && ['not_found', 'unauthenticated', 'forbidden'].includes(String(e.code))) {
          busy.current = false; setPending(false); return
        }
        failures++
      }
      timer = window.setTimeout(poll, Math.min(1000 * 2 ** failures, 8000))
    }
    void poll()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [id])

  async function cancel() {
    if (!id || cancelling) return
    const version = generation.current
    setCancelling(true)
    try {
      await read(api.POST('/tasks/{tid}/cancel', { params: taskParams(id), body: {} }))
    } catch (e) {
      if (version === generation.current) setError(errorText(e))
    } finally {
      if (version === generation.current) setCancelling(false)
    }
  }

  return { task, id, run, reset, cancel, submitting, cancelling, pending, error }
}

export function TaskStatus({ work }: { work: ReturnType<typeof useTask> }) {
  const task = work.task
  if (!task && !work.pending && !work.error) return null
  return <div className="task-status" role="status">
    <span>{task ? states[task.status] : work.submitting ? '正在提交' : '等待服务器'}
      {task?.result_expired && ' · 结果已过期'}
      {task?.error && ' · ' + task.error}
      {work.error && ' · ' + work.error}
    </span>
    {task && <small>排队 {Math.round(task.queued_ms)} ms · 计算 {Math.round(task.compute_ms)} ms · 网络 {Math.round(task.network_ms)} ms</small>}
    {work.pending && work.id && <button className="quiet" disabled={work.cancelling} onClick={() => void work.cancel()}>取消任务</button>}
  </div>
}
