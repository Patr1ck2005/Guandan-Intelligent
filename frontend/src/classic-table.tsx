import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { Wire } from './api'
import { Cards, combos, PlayingCard, rank, statusLabels } from './ui'
import './classic-table.css'

export const seatLabels = ['你', '下家', '搭档', '上家']
export type TablePanel = 'history' | 'analysis' | 'coach'
export const tablePanels = { history: '牌谱', analysis: '局面分析', coach: '教练' } as const
const directions = ['south', 'east', 'north', 'west'] as const
const places = ['头游', '二游', '三游', '末游']
const point = (id: number) => id % 54 >= 52 ? 15 + id % 54 - 52 : id % 54 % 13 + 2
const pointLabel = (value: number) => value === 15 ? '小王' : value === 16 ? '大王' : rank(value)

export function ClassicTable({ room, game, seconds, actions, children }: {
  room: Wire['Room']; game: Wire['GameSnapshot']; seconds: number
  actions: Wire['Action'][]; children: ReactNode
}) {
  const viewer = game.player_id
  const team = viewer % 2
  const recent = new Map(actions.map(action => [action.player, action]))
  const active = room.status === 'active'
  const actor = seatLabels[(game.current_player - viewer + 4) % 4]
  const placing = game.results.at(-1)?.positions
  const positions: unknown[] = game.round_over && Array.isArray(placing) ? placing : game.finished
  const message = game.round_over ? '本局已结算' :
    room.status === 'tribute' ? (room.allowed_actions?.includes('return') ? '请选择一张牌还贡' : '等待还贡') :
      room.status === 'paused' ? '牌桌暂停' : room.status === 'closed' ? '牌桌已结束' :
        game.current_player === viewer ? '轮到你出牌' : room.thinking ? actor + '正在决策' : '等待' + actor + '出牌'
  return <section className="classic-table" aria-label="当前牌桌" data-state-revision={room.state_revision}>
    <div className="classic-rail">
      <h1 title={room.name}>{room.name}</h1>
      <span className="board-phase">{statusLabels[room.status]}</span>
      <div className="board-score">
        <span>第 {game.round} 局 · 第 {game.trick} 墩</span>
        <span className="board-level">级牌 <b>{rank(game.level)}</b></span>
        <span className="board-teams">我方 <b>{rank(game.levels[team])}</b> <span aria-hidden="true">:</span> <b>{rank(game.levels[1-team])}</b> 对方</span>
      </div>
    </div>
    <div className="classic-stage">
      {[2,3,1,0].map(offset => {
        const seat = (viewer + offset) % 4
        const member = room.members.find(person => person.seat === seat)
        const move = recent.get(seat)
        const target = game.table.combo != null && game.table.last_player === seat
        const cards = target ? game.table.combo?.cards : move?.type === 'play' ? move.cards : undefined
        const count = offset === 0 ? game.hand.length : game.other_hand_sizes[String(seat)]
        const place = positions.indexOf(seat)
        const turn = active && game.current_player === seat
        const playerName = member?.name ?? 'AI'
        const flags = [member?.auto ? '托管' : '', member && !member.online ? '离线' : ''].filter(Boolean)
        return <div className={'seat-slot ' + directions[offset]} data-relative-seat={offset} key={seat}>
          <div className={'classic-seat' + (turn ? ' current' : '')}>
            <div className="seat-identity">
              <span className="seat-relation">{seatLabels[offset]}</span>
              <strong title={playerName}>{playerName}</strong>
            </div>
            <div className="seat-meta">
              <span>{place >= 0 ? places[place] : count + ' 张'}</span>
              {flags.length > 0 && <small>{flags.join(' · ')}</small>}
              {turn && <time aria-label={`${seatLabels[offset]}剩余 ${seconds} 秒`}>{seconds} 秒</time>}
            </div>
          </div>
          <div className={'seat-action' + (target ? ' target' : '')}
            aria-label={target ? '当前要压的牌' : seatLabels[offset] + '本墩动作'}>
            {cards?.length ? <>{target && game.table.combo && <small>要压 · {combos[game.table.combo.type] ?? game.table.combo.type}</small>}
              <Cards ids={cards} level={game.level}/></> :
              move?.type === 'pass' && <span className="seat-pass">过</span>}
          </div>
        </div>
      })}
      <div className="board-message"><span role="status">{message}</span></div>
    </div>
    {children}
  </section>
}

export function ClassicHand({ hand, level, selected, disabled, choose, clear, controls, tools, feedback }: {
  hand: Wire['Card'][]; level: number; selected: number[]; disabled: (id: number) => boolean
  choose: (id: number) => void; clear: () => void; controls: ReactNode; tools: ReactNode; feedback: ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  const [canScroll, setCanScroll] = useState(false)
  const rack = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const node = rack.current
    if (!node) { setCanScroll(false); return }
    const update = () => setCanScroll(node.scrollHeight > node.clientHeight + 1)
    const observer = new ResizeObserver(update)
    observer.observe(node)
    update()
    return () => observer.disconnect()
  }, [expanded, hand.length])
  const groups = new Map<number, Wire['Card'][]>()
  for (const card of hand) {
    const key = point(card.id)
    const group = groups.get(key)
    if (group) group.push(card)
    else groups.set(key,[card])
  }
  const button = (id: number) => <PlayingCard id={id} key={id} level={level} selected={selected.includes(id)}
    disabled={disabled(id)} choose={() => choose(id)}/>

  return <section className="hand-panel classic-hand" aria-label="我的手牌">
    <div className="hand-rail">
      <h2>我的手牌 <small>{hand.length} 张{canScroll ? ' · 可滑动' : ''}</small></h2>
      <div className="inline">
        {selected.length > 0 && <button className="quiet" onClick={clear}>清除选择</button>}
        {hand.length > 0 && <button className="quiet" aria-label="展开手牌" aria-pressed={expanded}
          onClick={() => setExpanded(!expanded)}>{expanded ? '按点数叠牌' : '展开'}</button>}
      </div>
    </div>
    {hand.length > 0 ? expanded ?
      <div ref={rack} className="classic-spread">{hand.map(card => button(card.id))}</div> :
      <div ref={rack} className="rank-rack">{Array.from(groups, ([value, cards]) =>
        <div className="rank-stack" key={value} role="group" aria-label={pointLabel(value) + ' · ' + cards.length + ' 张'}>
          {cards.map(card => button(card.id))}
        </div>)}</div> : <p className="empty-hand">本局你的手牌已出完。</p>}
    <div className="action-dock">
      {feedback}
      <div className="hand-actions">{controls}</div>
      <div className="table-tools" aria-label="牌桌工具">{tools}</div>
    </div>
  </section>
}

export function TableDrawer({ panel, close, children }: {
  panel: TablePanel | null; close: () => void; children: ReactNode
}) {
  const drawer = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const node = drawer.current
    if (panel && node && !node.open) node.showModal()
    if (!panel && node?.open) node.close()
  }, [panel])
  return <dialog ref={drawer} id="table-tools-drawer" className="table-drawer"
    aria-labelledby="table-tools-title" onCancel={event => { event.preventDefault(); close() }}>
    <div className="drawer-head">
      <h2 id="table-tools-title">{panel ? tablePanels[panel] : '牌桌工具'}</h2>
      <button className="quiet" onClick={close}>回牌桌</button>
    </div>
    <div className="drawer-content">{children}</div>
  </dialog>
}
