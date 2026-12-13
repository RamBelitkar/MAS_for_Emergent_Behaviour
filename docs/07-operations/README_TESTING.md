# Testing

**Status:** Design

## 1. Purpose and scope

The test strategy for the Python core, the desktop app and the distributed system, including research-specific tests (determinism, calibration, passivity) that ordinary software projects do not need.

## 2. Test levels

| Level | Tool | Location | Runs |
|---|---|---|---|
| Unit | pytest | `tests/unit/` | every change (< 1 min) |
| Property | Hypothesis | `tests/unit/properties/` | every change |
| Contract | pytest + JSON Schema | `tests/contracts/` | every change |
| Integration (one town) | pytest + mock agents | `tests/integration/town/` | every change (< 5 min) |
| Integration (multi-town, faults) | pytest launching processes on localhost | `tests/integration/distributed/` | before merge to main |
| Scenario / calibration | experiment runner with mock scenarios | `tests/scenarios/` | before experiments; nightly if available |
| LLM pipeline | pytest + in-process mock model (scripted responders, invalid output, server down, crash) | `tests/integration/test_llm_agents.py` | every change |
| LLM live | real model server: 10 agents × 200 ticks, trait sensitivity | `tests/integration/test_llm_live.py` (marked `llm`, skipped when Ollama is not reachable) | on lab PCs before runs |
| Renderer | Vitest + React Testing Library | `apps/desktop/renderer/src/**/*.test.tsx` | every change |
| End-to-end desktop | Playwright for Electron | `apps/desktop/e2e/` | before release |

## 3. What must be tested

**World Engine**
- Each action: valid case, each rejection reason.
- Invariants under random proposal streams (Hypothesis): no negatives, conservation, single location, every change has an event.
- Seeded resolution order stable.

**Economy and protocols**
- Order book matching against hand-computed cases.
- Cross-town trade state machine: exhaustive interleavings of message loss/duplication/crash at each step (small-scope model checking in `tests/unit/protocols/`).

**Agents**
- Response validation: malformed JSON, wrong action, missing evidence refs → never executed.
- Memory scoring/retrieval with fixed embeddings.
- Scheduler fairness and no double in-flight decisions.
- Model router with a fake HTTP server: timeouts, retries, errors.

**Determinism**
- Mock-agent run of 1000 ticks twice with the same seed → identical event logs (ignoring wall-clock fields).
- Resume from checkpoint → same continuation as uninterrupted run (mock agents, crash exactly at checkpoint).

**Distributed** ([README_FAULT_TOLERANCE](../04-network/README_FAULT_TOLERANCE.md) §8)
- Drop/duplicate/reorder, kills, partitions, observer outage.

**Research-specific**
- **Passivity**: in a baseline run, no observer→town traffic except acks/resend requests.
- **Calibration**: detectors on planted scenarios meet targets ([README_EMERGENCE_ENGINE](../05-research/README_EMERGENCE_ENGINE.md) §7).
- **Prompt review**: keyword scan of templates and pools for outcome terms.
- **Metric formulas**: hand-computed examples.
- **Leakage**: prediction features use only past data.
- **Replay**: event log → rebuilt state equals checkpoint hash.

## 4. Fixtures and fakes

- `MockAgent` and scenario agents.
- `FakeModelServer` (FastAPI app returning scripted responses, configurable latency and errors).
- `WorldBuilder` for small hand-made worlds.
- Fixed embedding stub (hash-based vectors) for memory tests.
- `dev up` helper to start N towns + observer on random ports in a temp dir.

## 5. Running

```bash
pytest -q                               # unit + contract + one-town integration
pytest -m distributed                   # multi-town and faults
pytest -m scenarios                     # calibration scenarios
pytest -m llm -s tests/integration/test_llm_live.py   # on a GPU PC with Ollama
pytest -m distributed tests/integration/test_experiment_harness.py   # M8: mini experiment end to end
pytest -m distributed tests/integration/test_offline_recovery.py     # a town killed mid-run resumes and catches up
cd apps/desktop && npm test && npm run e2e
```
M8 tests: `tests/unit/experiments/` (statistics against known values, review rules, manifest validation), `tests/unit/town/test_mitigation.py` (intervention accept/reject, replay of applied interventions), `prototype/tests/test_observer_export.py` (export, verify, re-import gives identical metrics), `prototype/tests/test_observer_mitigation.py` (policy triggers, cooldown, off by default) and the calibration suite, which now plants a conformity cascade and a polarised town next to two belief controls.

Lab PCs: `tests/unit/lab/test_lab.py` (lab file and derived configs resolve, bundles hold only their own private key with mode 600, install refuses to replace a different key, role detection, doctor treats absent peers as warnings and a wrong key as a failure, a town resumes when its database exists, connectivity modes) and `tests/integration/test_offline_recovery.py` ([README_FAULT_TOLERANCE](../04-network/README_FAULT_TOLERANCE.md) §8).

A local `scripts/check.sh` runs ruff, mypy, pytest (default markers) and renderer tests — the bar for merging.

## 6. Coverage targets

World Engine, economy, protocols, contracts: ≥ 90% line coverage. Others: ≥ 70%. Coverage is a guide, the listed behaviours are the requirement.

## 7. Acceptance criteria

All test groups in §3 exist and pass before the environment-ready gate.

## 8. Open questions

- Is a CI service available (GitHub Actions) for the repo? If so, run default markers on every push; distributed tests nightly.
