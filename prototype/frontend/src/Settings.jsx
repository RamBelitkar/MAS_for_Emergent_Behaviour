import React, { useEffect, useState } from 'react'

// New-game drawer. Agents are JSON so lab PC addresses and models can be pasted in.
const GROUPS = [
  ['Game', [['rounds', 'Rounds'], ['seed', 'Random seed'], ['round_delay', 'Delay between rounds (s)', 0.1]]],
  ['Economy', [['start_points', 'Starting points'], ['upkeep', 'Upkeep per round'], ['pool_start', 'Pool at start'],
    ['pool_cap', 'Pool maximum'], ['pool_regrow', 'Pool regrowth rate', 0.05], ['pool_min_regrow', 'Minimum regrowth'],
    ['max_harvest', 'Max harvest per round']]],
  ['Stealing & loans', [['max_steal', 'Max steal'], ['steal_success', 'Steal success chance', 0.05],
    ['caught_fine', 'Fine when caught'], ['loan_term', 'Loan term (rounds)']]],
]
const FLAGS = [['allow_steal', 'Stealing allowed'], ['allow_chat', 'Chat allowed'], ['memory', 'Agents remember past rounds'],
  ['governor', 'Governor may intervene']]

export default function Settings({ onStart, onClose, api }) {
  const [defs, setDefs] = useState(null)
  const [s, setS] = useState(null)
  const [agentsText, setAgentsText] = useState('')
  const [label, setLabel] = useState('')
  const [err, setErr] = useState('')
  const [health, setHealth] = useState(null)

  useEffect(() => {
    fetch(api('/api/settings/default')).then(r => r.json()).then(d => {
      setDefs(d)
      const saved = localStorage.getItem('lastSettings')
      const base = saved ? { ...d.mock, ...JSON.parse(saved) } : d.mock
      setS(base); setAgentsText(JSON.stringify(base.agents, null, 2))
    }).catch(() => setErr('The backend is not reachable on port 8000. Start it first.'))
  }, [])

  const set = (k, v) => setS({ ...s, [k]: v })
  const loadPreset = which => { const p = defs[which]; setS(p); setAgentsText(JSON.stringify(p.agents, null, 2)); setHealth(null) }
  const parseAgents = () => { try { setErr(''); return JSON.parse(agentsText) } catch { setErr('Agents is not valid JSON.'); return null } }
  const start = () => {
    const agents = parseAgents(); if (!agents) return
    const full = { ...s, agents }
    localStorage.setItem('lastSettings', JSON.stringify(full))
    onStart(full, label)
  }
  const check = async () => {
    const agents = parseAgents(); if (!agents) return
    const hosts = [...new Set(agents.map(a => a.host))]
    setHealth({ _checking: true })
    const r = await fetch(api('/api/hosts/check'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ hosts }) })
    setHealth(await r.json())
  }

  return (
    <>
      <div className="scrim" onClick={onClose} />
      <aside className="drawer">
        <div className="drawer-head"><h2>New game</h2><button className="ghost" onClick={onClose}>Close</button></div>
        <div className="drawer-body">
          {!s ? <p className={err ? 'bad-t' : 'mute'}>{err || 'Loading…'}</p> : <>
            <div className="presets">
              <button onClick={() => loadPreset('mock')}>Mock agents (no LLM)</button>
              <button onClick={() => loadPreset('lab_example')}>Lab PCs</button>
            </div>
            {GROUPS.map(([g, fields]) => (
              <div key={g} className="fs"><span className="label">{g}</span>
                <div className="fields">
                  {fields.map(([k, l, step]) => (
                    <label key={k} className="field">{l}
                      <input type="number" step={step || 1} value={s[k] ?? ''} onChange={e => set(k, Number(e.target.value))} /></label>
                  ))}
                </div>
              </div>
            ))}
            <div className="fs"><span className="label">Conditions</span>
              <div className="fields">
                {FLAGS.map(([k, l]) => (
                  <label key={k} className="field">{l}<input type="checkbox" checked={!!s[k]} onChange={e => set(k, e.target.checked)} /></label>
                ))}
                <label className="field">Death predictor
                  <select value={s.predictor || 'heuristic'} onChange={e => set('predictor', e.target.value)}>
                    <option value="heuristic">Hand-written formula</option>
                    <option value="learned">Trained model</option>
                  </select></label>
              </div>
              <div className="hint">Trained model = analysis/out/death_model.joblib (python -m analysis.train_predictor). Falls back to the formula if missing.</div>
            </div>
            <div className="fs"><span className="label">Experiment label</span>
              <input style={{ width: '100%' }} value={label} onChange={e => setLabel(e.target.value)} placeholder="e.g. baseline / governor-on / mixed-models" />
              <div className="hint">Saved with the game, so runs can be grouped when you analyse them.</div>
            </div>
            <div className="fs"><span className="label">Agents</span>
              <div className="hint">host <code>"mock"</code> = scripted agent. Otherwise the lab PC's Ollama address, e.g. <code>http://192.168.1.21:11434</code>.</div>
              <textarea rows={12} value={agentsText} onChange={e => setAgentsText(e.target.value)} spellCheck={false} />
              {health && <div className="health" style={{ marginTop: 6 }}>
                {health._checking ? <div className="mute">Checking…</div> : Object.entries(health).map(([h, v]) =>
                  <div key={h} className={v.ok ? 'ok-t' : 'bad-t'}>{v.ok ? '✓' : '✗'} {h} {v.ok ? `— ${v.models.join(', ') || 'no models installed'}` : `— unreachable (${v.error})`}</div>)}
              </div>}
            </div>
            {err && <p className="bad-t sm">{err}</p>}
          </>}
        </div>
        <div className="drawer-foot">
          <button onClick={check} disabled={!s}>Check PCs</button>
          <button className="primary" onClick={start} disabled={!s}>Start game</button>
        </div>
      </aside>
    </>
  )
}
