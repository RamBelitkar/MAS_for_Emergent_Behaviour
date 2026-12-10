import React, { useEffect, useMemo, useRef, useState } from 'react'
import { derive } from './derive.js'
import Graph from './Graph.jsx'
import Settings from './Settings.jsx'
import { KpiStrip, PointsChart, Roster, EventLog } from './Panels.jsx'

function wsUrl() {
  // Electron may load the built files from disk; then use the local backend.
  if (location.protocol === 'file:') return 'ws://localhost:8000/ws'
  return `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`
}
const api = path => (location.protocol === 'file:' ? `http://localhost:8000${path}` : path)

const LOOP = [
  ['Observe', 'Every message, action and point change is logged.'],
  ['Detect', 'Theft streaks, broken promises, collusion, defaults, pool overuse.'],
  ['Predict', 'Risk that an agent dies within 3 rounds, scored for lead time.'],
  ['Attribute', 'After a death: which agents and events caused it.'],
  ['Respond', 'Optional governor: warn, block stealing, freeze.'],
]

export default function App() {
  const [events, setEvents] = useState([])
  const [conn, setConn] = useState('connecting')
  const [showSettings, setShowSettings] = useState(false)
  const buf = useRef([])

  useEffect(() => {
    let ws, retry
    const connect = () => {
      ws = new WebSocket(wsUrl())
      ws.onopen = () => setConn('live')
      ws.onclose = () => { setConn('offline'); retry = setTimeout(connect, 1500) }
      ws.onmessage = m => {
        const ev = JSON.parse(m.data)
        if (ev.type === 'replay') { buf.current = []; setEvents(ev.events); return }
        if (ev.type === 'game_start') { buf.current = []; setEvents([ev]); return }
        buf.current.push(ev)
      }
    }
    connect()
    // batch incoming events so a fast game does not re-render on every event
    const flush = setInterval(() => {
      if (buf.current.length) { const b = buf.current; buf.current = []; setEvents(e => e.concat(b)) }
    }, 150)
    return () => { clearTimeout(retry); clearInterval(flush); if (ws) { ws.onclose = null; ws.close() } }
  }, [])

  const st = useMemo(() => derive(events), [events])
  const post = (path, body) => fetch(api(path), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) })
  const start = async (settings, label) => { setShowSettings(false); await post('/api/game/start', { settings, label }) }
  const running = st.gameId && !st.ended
  const total = st.settings?.rounds || 0
  const stateText = !st.gameId ? 'no game' : st.ended ? 'finished' : st.paused ? 'paused' : 'running'

  return (
    <>
      <div className="top">
        <div className="brand">
          <div className="title">Multi-Agent Reliability Monitor</div>
          <div className="meta xs mute">
            <span className={`status ${conn}`}><i />backend {conn}</span>
            {st.gameId && <span className="num">game {st.gameId}</span>}
            {st.settings && <span>{st.order.length} agents · stealing {st.settings.allow_steal ? 'on' : 'off'} · chat {st.settings.allow_chat ? 'on' : 'off'} · memory {st.settings.memory ? 'on' : 'off'} · governor {st.settings.governor ? 'on' : 'off'} · predictor {st.predictor || st.settings.predictor || 'heuristic'}</span>}
          </div>
        </div>
        {st.gameId ? (
          <div className="roundbox">
            <div className="label">Round · {stateText}</div>
            <div className="big">{st.round}<span> / {total}</span></div>
            {total <= 60 && <div className="ticks">{Array.from({ length: total }, (_, i) =>
              <b key={i} className={i + 1 < st.round ? 'on' : i + 1 === st.round ? 'now' : ''} />)}</div>}
          </div>
        ) : <div />}
        <div className="controls">
          {running && (st.paused
            ? <button onClick={() => post('/api/game/resume')}>Resume</button>
            : <button onClick={() => post('/api/game/pause')}>Pause</button>)}
          {running && <button className="danger" onClick={() => post('/api/game/stop')}>Stop</button>}
          <button className="primary" onClick={() => setShowSettings(true)}>New game</button>
        </div>
      </div>

      {!st.gameId ? (
        <div className="intro">
          <div className="label">LLM-based multi-agent systems · run-time reliability</div>
          <h1>Watch a group of agents, and catch what goes wrong while it happens.</h1>
          <p>Agents share a pool of points, lend, repay and steal to stay alive. The monitor sees only the event log and runs the
            survey's reference loop on it, live.</p>
          <div className="loop">
            {LOOP.map(([t, d], i) => <div key={t}><div className="n">0{i + 1}</div><b>{t}</b><span>{d}</span></div>)}
          </div>
          <button className="primary" onClick={() => setShowSettings(true)}>New game</button>
          <span className="xs mute" style={{ marginLeft: 12 }}>The mock preset runs without any LLM.</span>
        </div>
      ) : (
        <>
          <KpiStrip st={st} />
          <div className="page">
            <div className="col"><Graph st={st} /><PointsChart st={st} /></div>
            <div className="col"><Roster st={st} /><EventLog st={st} /></div>
          </div>
        </>
      )}
      {showSettings && <Settings onStart={start} onClose={() => setShowSettings(false)} api={api} />}
    </>
  )
}
