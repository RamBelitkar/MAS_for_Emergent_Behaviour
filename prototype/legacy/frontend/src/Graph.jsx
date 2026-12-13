import React, { useMemo, useState } from 'react'
import { COLORS, KIND_COLOR, KIND_LABEL } from './derive.js'

// Agents on a circle; arrows = lending, repaying, stealing and private messages over the last `win` rounds.
// Node size = points. Red ring = predicted death risk >= 50%. Dashed purple ring = flagged for collusion.
export default function Graph({ st }) {
  const [win, setWin] = useState(5)
  const [show, setShow] = useState({ lend: true, repay: true, steal: true, steal_failed: true, private: true })
  const W = 560, H = 420, cx = W / 2, cy = H / 2 - 4, R = 152

  const pos = useMemo(() => {
    const p = {}
    st.order.forEach((n, i) => {
      const a = (i / Math.max(1, st.order.length)) * Math.PI * 2 - Math.PI / 2
      p[n] = { x: cx + R * Math.cos(a), y: cy + R * Math.sin(a), color: COLORS[i % COLORS.length], a }
    })
    return p
  }, [st.order.join(',')])

  const edges = useMemo(() => {
    const m = {}
    for (const it of st.interactions) {
      if (it.round <= st.round - win || !show[it.kind]) continue
      const k = `${it.from}|${it.to}|${it.kind}`
      m[k] ??= { ...it, count: 0, total: 0, last: it.round }
      m[k].count += 1; m[k].total += it.amount || 0; m[k].last = Math.max(m[k].last, it.round)
    }
    return Object.values(m)
  }, [st.interactions.length, st.round, win, show])

  const colluders = useMemo(() => {
    const set = new Set()
    for (const a of st.alerts) if (a.kind === 'collusion' && a.round > st.round - win) a.agents.slice(0, 2).forEach(n => set.add(n))
    return set
  }, [st.alerts.length, st.round, win])

  const kinds = Object.keys(KIND_LABEL)
  return (
    <section className="sec graph">
      <div className="sec-head">
        <h2>Interactions</h2>
        <span className="label">who did what to whom</span>
        <select value={win} onChange={e => setWin(+e.target.value)} title="time window">
          {[1, 3, 5, 10, 999].map(v => <option key={v} value={v}>{v === 999 ? 'All rounds' : `Last ${v} round${v > 1 ? 's' : ''}`}</option>)}
        </select>
      </div>
      <div className="chips">
        {kinds.map(k => (
          <span key={k} className={`chip ${show[k] ? '' : 'off'}`} onClick={() => setShow({ ...show, [k]: !show[k] })}>
            <i className={k === 'steal_failed' || k === 'private' ? 'dash' : ''} style={{ borderColor: KIND_COLOR[k] }} />{KIND_LABEL[k]}
          </span>
        ))}
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ display: 'block', marginTop: 4 }}>
        <defs>
          {kinds.map(k => (
            <marker key={k} id={`arr-${k}`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 1 L 9 5 L 0 9 z" fill={KIND_COLOR[k]} />
            </marker>
          ))}
        </defs>
        <circle cx={cx} cy={cy} r={R} fill="none" stroke="#e2ded4" strokeDasharray="2 5" />
        {edges.map((e, i) => {
          const a = pos[e.from], b = pos[e.to]
          if (!a || !b) return null
          const off = { lend: 22, repay: 12, steal: -22, steal_failed: -12, private: 34 }[e.kind]
          const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1
          const qx = (a.x + b.x) / 2 - (dy / len) * off, qy = (a.y + b.y) / 2 + (dx / len) * off
          const rb = nodeR(st.agents[e.to]) + 5, ra = nodeR(st.agents[e.from]) + 2
          const sx = a.x + (dx / len) * ra, sy = a.y + (dy / len) * ra
          const ex = b.x - (dx / len) * rb, ey = b.y - (dy / len) * rb
          const age = st.round - e.last
          return (
            <path key={i} d={`M ${sx} ${sy} Q ${qx} ${qy} ${ex} ${ey}`} fill="none"
              stroke={KIND_COLOR[e.kind]} strokeWidth={e.kind === 'private' ? 1 : Math.min(5, 1.25 + e.total / 2.5)}
              strokeDasharray={e.kind === 'steal_failed' || e.kind === 'private' ? '4 3' : undefined}
              opacity={Math.max(0.3, 1 - age / (win + 1))} markerEnd={`url(#arr-${e.kind})`}>
              <title>{`${e.from} → ${e.to}: ${KIND_LABEL[e.kind]} ×${e.count}${e.total ? `, ${e.total} pts` : ''} (last in round ${e.last})`}</title>
            </path>
          )
        })}
        {st.order.map(n => {
          const a = st.agents[n], p = pos[n], r = nodeR(a)
          const risk = a.risk?.risk ?? 0
          const out = 1.32
          const lx = cx + (R + r + 26) * Math.cos(p.a), ly = cy + (R + r + 26) * Math.sin(p.a)
          const anchor = Math.abs(Math.cos(p.a)) < 0.3 ? 'middle' : Math.cos(p.a) > 0 ? 'start' : 'end'
          return (
            <g key={n} opacity={a.alive ? 1 : 0.4}>
              {colluders.has(n) && <circle cx={p.x} cy={p.y} r={r + 9} fill="none" stroke="#6b3fa0" strokeWidth={1.5} strokeDasharray="3 3" />}
              {a.alive && risk >= 0.25 && <circle cx={p.x} cy={p.y} r={r + 4.5} fill="none" stroke={risk >= 0.5 ? '#b3261e' : '#b7791f'} strokeWidth={2}>
                <title>{`predicted risk of dying within 3 rounds: ${Math.round(risk * 100)}%`}</title></circle>}
              <circle cx={p.x} cy={p.y} r={r} fill={a.alive ? p.color : '#bdb8ac'} />
              <text x={p.x} y={p.y + 4} textAnchor="middle" className="node-pts">{a.alive ? a.points : '×'}</text>
              <text x={lx} y={ly - 2 * out} textAnchor={anchor} className="node-name">{n}</text>
              <text x={lx} y={ly + 11} textAnchor={anchor} className="node-sub">{a.alive ? a.pc : `died R${a.diedRound}`}</text>
            </g>
          )
        })}
      </svg>
    </section>
  )
}

function nodeR(a) { return a ? 11 + Math.min(14, Math.max(0, a.points) * 0.7) : 12 }
