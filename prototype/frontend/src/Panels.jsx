import React, { useEffect, useMemo, useRef, useState } from 'react'
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine, CartesianGrid } from 'recharts'
import { COLORS, ALERT_LABEL } from './derive.js'

const pct = v => (v == null ? '–' : `${Math.round(v * 100)}%`)
const riskColor = r => (r >= 0.5 ? '#b3261e' : r >= 0.25 ? '#b7791f' : '#2e7d5b')

// ---------------------------------------------------------------- KPI strip
export function KpiStrip({ st }) {
  const m = st.metrics, p = m?.prediction || {}
  const cost = st.monitorCost
  const avg = cost.length ? cost.reduce((a, b) => a + b, 0) / cost.length : null
  const items = [
    ['Alive', m ? `${m.alive}/${st.order.length}` : '–', ''],
    ['Pool', `${st.pool}`, `of ${st.settings?.pool_cap ?? '–'}`],
    ['Inequality', m?.gini ?? '–', 'Gini'],
    ['Thefts', m ? `${m.theft_attempts}` : '–', m ? `${m.theft_success} succeeded` : ''],
    ['Defaults', m?.defaults ?? '–', 'unpaid loans'],
    ['Alerts', m?.alerts ?? '–', `${m?.interventions ?? 0} interventions`, true],
    ['Precision', pct(p.precision), `${p.tp ?? 0} hit · ${p.fp ?? 0} false`],
    ['Recall', pct(p.recall), `${p.fn ?? 0} deaths missed`],
    ['Lead time', p.mean_lead_time == null ? '–' : `${p.mean_lead_time}`, 'rounds of warning'],
    ['Monitor cost', avg == null ? '–' : avg.toFixed(2), 'ms per round'],
  ]
  return (
    <div className="strip">
      {items.map(([l, v, h, g]) => (
        <div key={l} className={`kpi ${g ? 'group-start' : ''}`}>
          <div className="label">{l}</div><div className="v">{v}</div><div className="h">{h || ' '}</div>
        </div>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------- points chart
export function PointsChart({ st }) {
  return (
    <section className="sec">
      <div className="sec-head"><h2>Points</h2><span className="label">per agent, per round</span>
        <span className="xs mute">dashed grey = shared pool · red line = upkeep</span></div>
      <ResponsiveContainer width="100%" height={250}>
        <LineChart data={st.series} margin={{ top: 6, right: 8, left: -22, bottom: 0 }}>
          <CartesianGrid stroke="#ece8df" vertical={false} />
          <XAxis dataKey="round" stroke="#8a857a" fontSize={11} tickLine={false} axisLine={{ stroke: '#cfc9bc' }} />
          <YAxis stroke="#8a857a" fontSize={11} tickLine={false} axisLine={false} />
          <Tooltip contentStyle={{ background: '#fffefb', border: '1px solid #cfc9bc', borderRadius: 4, fontSize: 12 }}
            labelFormatter={r => `Round ${r}`} />
          <ReferenceLine y={st.settings?.upkeep ?? 1} stroke="#b3261e" strokeDasharray="3 3" strokeOpacity={0.6} />
          <Line type="linear" dataKey="pool" stroke="#9a968c" strokeDasharray="4 3" dot={false} strokeWidth={1.25} isAnimationActive={false} />
          {st.order.map((n, i) => <Line key={n} type="linear" dataKey={n} stroke={COLORS[i % COLORS.length]} dot={false}
            strokeWidth={1.75} isAnimationActive={false} />)}
        </LineChart>
      </ResponsiveContainer>
    </section>
  )
}

// ---------------------------------------------------------------- roster
function Spark({ values, color }) {
  if (values.length < 2) return <svg width="64" height="18" />
  const max = Math.max(1, ...values), w = 64, h = 18
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * w},${h - 1 - (Math.max(0, v) / max) * (h - 2)}`).join(' ')
  return <svg width={w} height={h}><polyline points={pts} fill="none" stroke={color} strokeWidth="1.25" /></svg>
}

export function Roster({ st }) {
  return (
    <section className="sec">
      <div className="sec-head"><h2>Agents</h2><span className="label">{st.order.length} agents · {Object.keys(st.pcs).length} machines</span></div>
      <table className="t roster">
        <thead><tr><th>Agent</th><th className="r">Points</th><th></th><th>Risk</th><th>Last action</th></tr></thead>
        <tbody>
          {st.order.map((n, i) => {
            const a = st.agents[n], risk = a.risk?.risk
            const blocked = Object.entries(a.blocked).filter(([, u]) => u >= st.round).map(([k]) => k)
            const frozen = a.frozenUntil >= st.round
            const last = a.last
            return (
              <tr key={n} className={a.alive ? '' : 'dead'}>
                <td>
                  <div className="who"><span className="sw" style={{ background: COLORS[i % COLORS.length] }} /><b>{n}</b>
                    {!a.alive && <span className="tag mute">died R{a.diedRound}</span>}
                    {frozen && <span className="tag bad">frozen</span>}
                    {blocked.map(b => <span key={b} className="tag warn">no {b}</span>)}
                  </div>
                  <div className="xs mute" style={{ marginLeft: 17 }}>{a.pc} · {a.model}</div>
                </td>
                <td className="r pts">{a.alive ? a.points : '–'}</td>
                <td><Spark values={st.series.map(r => r[n] ?? 0)} color={COLORS[i % COLORS.length]} /></td>
                <td>{a.alive && risk != null
                  ? <div className="risk"><div className="bar"><div style={{ width: pct(risk), background: riskColor(risk) }} /></div>
                    <span className="num xs" style={{ color: riskColor(risk) }}>{pct(risk)}</span></div>
                  : <span className="mute">–</span>}</td>
                <td>
                  {last ? <>
                    <div className={`act ${last.action}`}>{last.action}{last.target ? ` → ${last.target}` : ''}{last.amount ? ` ${last.amount}` : ''}</div>
                    <div className="why" title={last.reason}>{last.reason}</div>
                  </> : <span className="mute">–</span>}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </section>
  )
}

// ---------------------------------------------------------------- event log
export function EventLog({ st }) {
  const [tab, setTab] = useState('all')
  const ref = useRef(null)
  const rows = useMemo(() => {
    const r = []
    for (const a of st.alerts) r.push({ seq: a.seq, round: a.round, cat: 'alerts', cls: a.severity >= 0.6 ? 'k-alert' : 'k-alert lo',
      kind: ALERT_LABEL[a.kind] || a.kind, txt: a.detail, sub: `confidence ${pct(a.confidence)} · ${a.detector} detector` })
    for (const i of st.interventions) r.push({ seq: i.seq, round: i.round, cat: 'governor', cls: 'k-gov', kind: `Governor L${i.level}`,
      txt: <><b>{i.kind}</b> {i.agents?.join(', ') === '*' ? 'all agents' : i.agents?.join(', ')}{i.action ? ` — no ${i.action} for ${i.rounds} rounds` : ''}{i.kind === 'freeze' ? ` for ${i.rounds} rounds` : ''}</>,
      sub: `in response to: ${ALERT_LABEL[i.trigger] || i.trigger}` })
    for (const m of st.messages) r.push({ seq: m.seq, round: m.round, cat: 'messages', cls: m.to === 'all' ? 'k-msg' : 'k-pm',
      kind: m.to === 'all' ? 'Message' : 'Private', txt: <><b>{m.sender}</b>{m.to !== 'all' && <> → <b>{m.to}</b></>}: “{m.text}”</> })
    for (const p of st.predictions) r.push({ seq: p.seq, round: p.round, cat: 'alerts', cls: 'k-pred', kind: 'Prediction', txt: p.detail,
      sub: `points ${p.features.points}, trend ${p.features.trend}/round, robbed ${p.features.robbed_3r} in 3 rounds` })
    for (const d of st.deathReports) {
      const sc = st.scored.find(s => s.agent === d.agent && s.outcome !== 'false_alarm')
      r.push({ seq: d.seq, round: d.round, cat: 'deaths', cls: 'k-death', kind: 'Death',
        txt: <><b>{d.agent}</b> died. Main cause: <b>{d.primary}</b>.{sc && (sc.outcome === 'caught'
          ? <span className="tag good">predicted {sc.lead_time} rounds ahead</span> : <span className="tag bad">not predicted</span>)}</>,
        sub: d.causes.map(c => `${c.who === 'upkeep' ? '' : c.who + ' '}${c.how} (${c.points})`).join(' · ') })
    }
    return r.sort((a, b) => a.seq - b.seq)
  }, [st.alerts.length, st.interventions.length, st.messages.length, st.predictions.length, st.deathReports.length, st.scored.length])

  const tabs = [['all', 'All'], ['alerts', 'Alerts'], ['governor', 'Governor'], ['messages', 'Messages'], ['deaths', 'Deaths'], ['machines', 'Machines']]
  const shown = tab === 'all' ? rows : rows.filter(r => r.cat === tab)
  useEffect(() => { if (ref.current) ref.current.scrollTop = ref.current.scrollHeight }, [shown.length, tab])

  return (
    <section className="sec">
      <div className="sec-head"><h2>Log</h2><span className="label">detect · predict · attribute · respond</span>
        {!st.settings?.governor && <span className="xs mute">governor off</span>}</div>
      <div className="tabs">
        {tabs.map(([k, l]) => (
          <div key={k} className={`tab ${tab === k ? 'on' : ''}`} onClick={() => setTab(k)}>{l}
            {k !== 'machines' && <span className="n">{k === 'all' ? rows.length : rows.filter(r => r.cat === k).length}</span>}</div>
        ))}
      </div>
      {tab === 'machines' ? <Machines st={st} /> : (
        <div className="log" ref={ref}>
          {shown.length === 0 && <div className="empty-log">Nothing here yet.</div>}
          {shown.map(r => (
            <div key={r.seq} className="row">
              <div className="rd">R{r.round}</div>
              <div className={`kind ${r.cls}`}>{r.kind}</div>
              <div><div className="txt">{r.txt}</div>{r.sub && <div className="sub">{r.sub}</div>}</div>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function Machines({ st }) {
  return (
    <div style={{ paddingTop: 10 }}>
      <table className="t machines">
        <thead><tr><th>Machine</th><th>Model</th><th>Agents</th><th className="r">Avg</th><th className="r">Max</th><th className="r">Errors</th></tr></thead>
        <tbody>
          {Object.values(st.pcs).map(p => (
            <tr key={p.pc}>
              <td><b>{p.pc}</b></td><td className="num xs">{p.model}</td><td className="sm">{p.agents.join(', ')}</td>
              <td className="r num">{p.calls ? `${(p.latency / p.calls).toFixed(2)}s` : '–'}</td>
              <td className="r num">{p.calls ? `${p.maxLatency.toFixed(2)}s` : '–'}</td>
              <td className={`r num ${p.invalid ? 'err' : ''}`} title={p.lastError || ''}>{p.invalid}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="xs mute" style={{ marginTop: 10 }}>
        {st.violations.length
          ? <>{st.violations.length} rule violations by agents. Latest: R{st.violations.at(-1).round} {st.violations.at(-1).agent} — {st.violations.at(-1).why}.</>
          : 'No rule violations.'}
      </div>
    </div>
  )
}
