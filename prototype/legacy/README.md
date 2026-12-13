# LLM multi-agent reliability testbed

The implementation for the survey *Toward Real-Time Reliability in LLM-Based Multi-Agent Systems*.
LLM agents on the lab PCs play a survival game: they harvest from a shared pool, lend, repay and steal.
The laptop runs the game, logs every event, and runs a **monitor** that implements the survey's reference
loop (Section 10.2): **observe → detect → predict → attribute → respond**.

```
Lab PC 1-3 (Ollama, 2 agents each)  ──LAN──►  Laptop: world server + monitor + dashboard
```

## Run it on one laptop (no LLM needed)

First time (needs Python 3.10+ and Node.js 18+):
```bash
pip install -r requirements.txt
cd frontend && npm install && npm run build && cd ..
```
Then, every time:
```bash
python -m uvicorn backend.server:app --port 8000     # from this folder
```
Open http://localhost:8000 → **New game** → *Preset: mock agents* → **Start game**.
The mock agents are scripted (honest, thief, lender, opportunist) so everything can be built and
tested before the lab.

Desktop app (optional): `cd electron && npm install && npm start` (it starts the backend itself).

UI development with hot reload: run the backend, then `cd frontend && npm run dev` and open http://localhost:5173.
After UI changes, `npm run build` so the backend serves the new version.

## Run it in the lab

On each lab PC (8 GB RAM, CPU only):
1. Install Ollama, then `ollama pull qwen2.5:3b` (or `llama3.2:3b`, `gemma2:2b`; use `qwen2.5:1.5b` if slow).
2. Set the environment variable `OLLAMA_HOST=0.0.0.0` and restart Ollama, so the laptop can reach it.
3. Allow inbound TCP port **11434** in Windows Firewall.

On the laptop: **New game** → *Preset: lab PCs*, replace `PC1-IP` etc. with the real addresses
(`ipconfig` on each PC), press **Check PCs**, then **Start game**. Set *Round delay* to 0: the LLMs are slow enough.

## Batches of games (experiments)

```bash
python -m backend.headless --games 10 --label baseline
python -m backend.headless --games 10 --governor --label governor
python -m backend.headless --games 10 --no-steal --label no-steal
```
Every event of every game is stored in `data/events.db` (SQLite, tables `games` and `events`), with the
experiment label, for analysis.

## Analysis (for the paper)

```bash
python -m analysis.train_predictor --db data/events.db     # death predictor: formula vs logistic vs boosted trees
python -m analysis.report --db data/events.db --baseline baseline   # compare experiment conditions
```
Outputs go to `analysis/out/`: `report.md` (tables + figures), `conditions.csv`, `games.csv`,
`predictor_metrics.json` and `fig_*.png`. Cross-validation splits by game, so no game is in both
training and test data. The trained model is saved as `death_model.joblib`; choose
**Death predictor → Trained model** in New game to use it live.

`data/mock.db` holds 90 scripted games (labels baseline / governor / no-steal) for testing the
pipeline: `python -m analysis.report --db data/mock.db`. Its numbers are **not findings**.
Retrain the predictor on LLM games before using it for results.

## Where things are

| File | What it does |
|---|---|
| `backend/config.py` | Game settings and agent list (mock and lab layouts) |
| `backend/agents.py` | Ollama agent (prompt, JSON schema) and scripted mock agent |
| `backend/world.py` | The game: points ledger, rules, loans, thefts, deaths. Agents only *request* actions |
| `backend/monitor.py` | Detectors, death predictor (lead time, precision, recall), attribution, governor |
| `backend/runner.py` | Wires world → event log → monitor; measures monitor cost per round |
| `backend/server.py` | FastAPI + WebSocket for the dashboard |
| `backend/headless.py` | Runs batches of games without the UI |
| `backend/features.py` | Per-agent features, shared by the live monitor and the analysis |
| `analysis/` | Predictor training and experiment report |
| `frontend/` | React dashboard (agent cards, interaction graph, alerts, messages, death reports, metrics, PCs) |
| `electron/` | Desktop wrapper |

## The monitor sees only events

`Monitor` receives the same event stream that is written to the log and never reads the world's
state. Its interventions go back through `World.submit_command`. This keeps the separation the
survey asks for: an external monitor whose overhead (`monitor_cost`) and accuracy can be measured.

## Not done yet

- Optional LLM judge on the laptop GPU to read messages for deception and threats, compared with the
  rule-based detectors on speed and accuracy.
- Detector accuracy against hand-labelled LLM behaviour (e.g. was a "broken promise" really a lie?).
