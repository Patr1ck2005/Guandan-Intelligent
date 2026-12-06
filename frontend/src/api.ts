import createClient from 'openapi-fetch'
import type { components, paths } from './api.generated'

export type Wire = components['schemas']
export type User = NonNullable<Wire['Session']['user']>
export type Selection = Wire['Selection']
export const demo = import.meta.env.DEV && new URLSearchParams(location.search).has('demo')

let csrf = ''
export const api = createClient<paths>({
  baseUrl: '/api/v1',
  credentials: 'same-origin',
  fetch: demo ? async request => (await import('./demo')).fixtureFetch(request) : undefined,
})

api.use({
  onRequest({ request }) {
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method)) request.headers.set('X-CSRFToken', csrf)
    return request
  },
  onResponse({ response, schemaPath }) {
    if (response.status === 401 && schemaPath !== '/login' && schemaPath !== '/redeem') {
      window.dispatchEvent(new Event('session-expired'))
    }
    return response
  },
})

export class ApiError extends Error {
  constructor(public code: string, message: string, public requestId = '') { super(message) }
}

export async function read<T>(work: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await work
  if (response.ok && data !== undefined) return data
  const detail = (error as Wire['Error'] | undefined)?.error
  throw new ApiError(detail?.code ?? 'response_error', detail?.message ?? '请求未能完成', detail?.request_id)
}

export function acceptSession(session: Wire['Session']) {
  csrf = session.csrf_token
  return session.user
}

export async function getSession() {
  return acceptSession(await read(api.GET('/session')))
}

export async function modelOptions(signal?: AbortSignal) {
  const [menu, preferences] = await Promise.all([
    read(api.GET('/llm/profiles', { signal })),
    read(api.GET('/preferences', { signal })),
  ])
  const selection = preferences.selection
  return {
    profiles: menu.profiles,
    selection: selection && menu.profiles[selection.profile]?.models.includes(selection.model) &&
      (selection.funding !== 'site' || menu.profiles[selection.profile].site_available !== false) ? selection : null,
  }
}

export const roomParams = (rid: string) => ({ path: { rid } })
export const taskParams = (tid: string) => ({ path: { tid } })

export const terminal = (status: Wire['Task']['status']) => status !== 'queued' && status !== 'running'
export function errorText(error: unknown) {
  if (error instanceof ApiError) return error.message + (error.requestId ? '（请求 ' + error.requestId.slice(0, 8) + '）' : '')
  if (error instanceof TypeError) return '连接中断，请检查网络后重试'
  return error instanceof Error ? error.message : '操作未完成'
}
