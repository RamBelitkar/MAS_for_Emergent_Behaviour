# How the prototype maps to the architecture documents

The prototype in this folder is a working first version of the design in
`README_ARCHITECTURE_ELECTRON.md` and `README_AGENT_ROLES_AND_WORKING.md`. It covers
**Phase 1 (one town)** and **Phase 4 (observation station)** in a simplified form, plus an
analysis pipeline for the paper. It is meant to be extended toward the full design, not to
replace it.

## What already matches

| Architecture document | Prototype |
|---|---|
| World Engine validates every proposed action; the LLM never edits state | `backend/world.py` owns the points ledger. Agents return a JSON proposal; invalid ones are rejected and logged as `rule_violation` |
| Structured output, validated; never execute malformed output | `backend/agents.py` sends a JSON schema to Ollama. Bad output becomes `invalid_output` and a `pass` |
| Model assignment per agent, behind an adapter | Each agent in the config has its own `host` and `model` (`OllamaAgent`, or `MockAgent` for testing without LLMs) |
| Append-only event log, SQLite | Every event is stored in `data/events.db` (`games`, `events` tables) |
| Simple round/tick protocol for the first prototype | Turn-based rounds; all agents decide in parallel, the world resolves in random order |
| Monitoring is passive in baseline runs; intervention is a separate condition | The monitor reads only the event stream. The governor (interventions) is **off by default** and is a setting per game |
| Observation, interaction graph, timeline, alerts, emergence analysis | `backend/monitor.py` + the React dashboard: interaction graph, log, detectors for collusion, broken promises, theft streaks, pool overuse, inequality |
| Pause, resume, safe stop | Dashboard controls; events are saved as they happen |
| Record configuration, model and seed for every run | Game settings (agents, models, seed, rules, label) are stored with each game |
| Store decision summaries, not chain-of-thought | Agents give a one-line `reason` with each action |
| Electron + React | `frontend/` (React) and `electron/` (desktop shell) |

## What is simplified

| Architecture document | Prototype now | Next step |
|---|---|---|
| One town per PC, towns linked peer-to-peer | One world on the monitoring laptop; the lab PCs run only the LLMs (Ollama) | Run one `World` per PC and add cross-town messages/trades (Phase 3) |
| Rich agent state: needs, goals, beliefs, relationships, skills, location | Points, loans, recent history (memory), messages | Add goals, relationships and a trust score to the observation and to the JSON response |
| Resources: food, wood, tools; gather, build, trade | One resource (points) from a shared, regrowing pool; harvest, lend, repay, steal | Replace points with an inventory; add trade proposals |
| Roles (gatherer, trader, mediator…) | No roles for LLM agents (mock agents have scripted personas for testing only) | Add starting role profiles in the agent config |
| Node.js orchestration | Python (FastAPI) backend; the document lists Python for analysis services | Keep Python, or port if the team prefers Node |
| Monitor on a 4th PC | Monitor runs on the laptop that hosts the world (separate component, reads only events) | Stream events to a separate machine when towns are distributed |

## Added beyond the documents

- **Death predictor with lead time** (`backend/features.py`, `analysis/train_predictor.py`): predicts an agent's
  death 3 rounds ahead and reports precision, recall and rounds of warning — the measurement the survey
  says no multi-agent study reports.
- **Attribution**: after each death, which agents and events caused it.
- **Experiment report** (`analysis/report.py`): compares conditions with statistics and figures.
- **Lab check** (`backend/labcheck.py`): tests every lab PC's Ollama before a run.

See `README.md` in this folder to run it.
