import fixtures from '../../contracts/examples.json'
import algorithms from '../../contracts/algorithms.json'

const examples = fixtures.examples
const room = new URLSearchParams(location.search).get('demo') || 'room'
const name = room in examples ? room as keyof typeof examples : 'room'
const initial = examples[name]
const json = (value: unknown, status = 200) => Response.json(value, { status })

export function fixtureFetch(request: Request): Response {
  const path = new URL(request.url).pathname.replace('/api/v1', '')
  if (path === '/session') return json({ csrf_token: 'demo', user: { id: 'demo-user', name: '演示玩家', role: 'user', active: true } })
  if (path === '/catalog') return json({ api_version: '1.0.0', rules_version: 'synthetic', algorithms, llm_profiles: {}, capabilities: {} })
  if (path === '/llm/profiles') return json({ profiles: {}, params: {} })
  if (path === '/rooms') return json({ rooms: [{ room_id: 'demo-room', name: '演示牌桌', status: 'active', players: 1 }] })
  if (path === '/rooms/demo-room') return json(initial.schema === 'Room' ? initial.value : examples.room.value)
  if (path === '/rooms/demo-room/presence') return json({ ok: true })
  if (path === '/preferences') return json({ selection: null })
  if (path === '/credentials') return json({ credentials: [] })
  if (path === '/usage') return json(examples.usage.value)
  if (path === '/replays') return json(examples.replay_list.value)
  if (path === '/replays/demo-room/1/0') return json(examples.replay_position.value)
  return json({ error: { code: 'demo_read_only', message: '这是合成样例预览。连接开发服务后可操作。' } }, 409)
}
