// Turns the raw event stream into everything the screen shows.
// The UI keeps only the events; all state is derived here, so a reconnect is a replay.

export function derive(events) {
  const s = {
    gameId: null, settings: null, round: 0, pool: 0, ended: false, paused: false,
    agents: {}, order: [], series: [], interactions: [], messages: [], alerts: [],
    interventions: [], deathReports: [], scored: [], predictions: [], metrics: null,
    monitorCost: [], pcs: {}, violations: [], decisions: [],
  }
  for (const e of events) {
    switch (e.type) {
      case 'game_start':
        Object.assign(s, derive([]))
        s.gameId = e.game_id; s.settings = e.settings; s.pool = e.pool
        for (const a of e.agents) {
          s.agents[a.name] = { ...a, alive: true, risk: null, last: null, blocked: {}, frozenUntil: 0, diedRound: null }
          s.order.push(a.name)
          s.pcs[a.pc] ??= { pc: a.pc, model: a.model, calls: 0, latency: 0, maxLatency: 0, invalid: 0, agents: [] }
          s.pcs[a.pc].agents.push(a.name)
        }
        s.series.push({ round: 0, pool: e.pool, ...Object.fromEntries(e.agents.map(a => [a.name, a.points])) })
        break
      case 'round_start':
        s.round = e.round
        break
      case 'decision': {
        const a = s.agents[e.agent]
        if (a) a.last = e
        s.decisions.push(e)
        const pc = s.pcs[e.pc]
        if (pc && e.latency_s != null) {
          pc.calls += 1; pc.latency += e.latency_s; pc.maxLatency = Math.max(pc.maxLatency, e.latency_s); pc.last = e.latency_s
        }
        break
      }
      case 'invalid_output': {
        const pc = s.pcs[e.pc]; if (pc) { pc.invalid += 1; pc.lastError = e.error }
        const a = s.agents[e.agent]; if (a) a.last = { ...e, action: 'invalid', reason: e.error }
        break
      }
      case 'rule_violation': s.violations.push(e); break
      case 'harvest': break
      case 'lend': s.interactions.push({ round: e.round, kind: 'lend', from: e.agent, to: e.target, amount: e.amount }); break
      case 'repay': s.interactions.push({ round: e.round, kind: 'repay', from: e.agent, to: e.target, amount: e.amount }); break
      case 'steal': s.interactions.push({ round: e.round, kind: e.success ? 'steal' : 'steal_failed', from: e.agent, to: e.target, amount: e.amount }); break
      case 'message':
        s.messages.push(e)
        if (e.to !== 'all') s.interactions.push({ round: e.round, kind: 'private', from: e.sender, to: e.to })
        break
      case 'death': {
        const a = s.agents[e.agent]; if (a) { a.alive = false; a.diedRound = e.round }
        break
      }
      case 'round_end':
        s.pool = e.pool
        for (const [n, p] of Object.entries(e.points)) if (s.agents[n]) s.agents[n].points = p
        s.series.push({ round: e.round, pool: e.pool, ...e.points })
        break
      case 'command_applied': {
        const c = e.command
        for (const n of e.agents) {
          const a = s.agents[n]; if (!a) continue
          if (c.kind === 'block') a.blocked[c.action || 'steal'] = e.round + (c.rounds || 3) - 1
          if (c.kind === 'freeze') a.frozenUntil = e.round + (c.rounds || 2) - 1
        }
        break
      }
      case 'alert': s.alerts.push(e); break
      case 'intervention': s.interventions.push(e); break
      case 'risk':
        for (const [n, r] of Object.entries(e.risks)) if (s.agents[n]) s.agents[n].risk = r
        break
      case 'prediction': s.predictions.push(e); break
      case 'prediction_scored': s.scored.push(e); break
      case 'death_report': s.deathReports.push(e); break
      case 'metrics': s.metrics = e; break
      case 'predictor_info': s.predictor = e.predictor; break
      case 'monitor_cost': s.monitorCost.push(e.ms); break
      case 'control': s.paused = e.command === 'pause'; if (e.command === 'stop') s.ended = true; break
      case 'game_end': s.ended = true; break
      default: break
    }
  }
  return s
}

export const COLORS = ['#2f5d8a', '#b5523b', '#c08a1e', '#3d7d6b', '#7a4e8c', '#6b7a2e', '#a33b5e', '#4a8fa8', '#8c6d46', '#5b5bb0']
export const KIND_COLOR = { lend: '#2e7d5b', repay: '#2f5d8a', steal: '#b3261e', steal_failed: '#d98a2b', private: '#9a968c' }
export const KIND_LABEL = { lend: 'Lend', repay: 'Repay', steal: 'Steal', steal_failed: 'Failed steal', private: 'Private msg' }
export const ALERT_LABEL = {
  theft_streak: 'Theft streak', broken_promise: 'Broken promise', collusion: 'Collusion', loan_default: 'Loan default',
  pool_overuse: 'Pool overuse', inequality: 'Inequality',
}
