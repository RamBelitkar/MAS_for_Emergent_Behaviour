# Experiment `dev-smoke`: isolated vs connected towns (development pilot)

**Status:** Pilot run (M8), mock agents only. Not a registered experiment: it checks the harness and
estimates variance; it does not test H3.

- File: [configs/experiments/dev-smoke.yaml](../../configs/experiments/dev-smoke.yaml)
- Hypothesis: H3 (connectivity), [README_RESEARCH_OBJECTIVES](../01-project/README_RESEARCH_OBJECTIVES.md)
- Conditions: `isolated` (`network.topology: none`) vs `connected` (`network.topology: full_mesh`)
- Repeats: 3 per condition, seeds 1000–1002; 3 towns × 12 mock agents; 200 ticks
- Primary metric: `cross_town_tie_share` (society scope). Secondary: `cross_town_messages` (manipulation check)

## Review checklist (README_EXPERIMENT_PROTOCOL §4)

- [x] No outcome words in prompt templates, trait texts, subagent tasks or agent-facing config text
      (`python -m mas.experiments review configs/experiments/dev-smoke.yaml`: PASS, 31 texts)
- [x] Conditions differ only in the declared variable: `network.topology` in each of the three towns
- [x] Same prompt template versions (one code base; versions in every run manifest)
- [x] Observer passive (no `observer_config`, `mitigation.allowed_types` empty)
- [x] No preset institutions
- [x] Models: `mock` only (no digest needed)
- [ ] Population file fixed: not used; populations are drawn from the seed (same seed → same population in
      both conditions, recorded in `population_<town>.json`)

## Pilot result (M8)

All 6 runs healthy and verified. The connected condition worked (13.7 cross-town messages per 50-tick
window vs 0; difference 95% CI [10.4, 19.0]), but the primary metric is 0 in both conditions: mock
agents never trade or message directly across towns within 200 ticks, so no cross-town ties form.

Decision: `cross_town_messages` was added **after** the pilot as a manipulation check and is labelled
as such; the primary metric is unchanged. Before H3 can be tested, the experiment needs LLM agents
(or a mock policy that uses cross-town direct messages and trades) and a power estimate from a pilot
where the primary metric varies. The full generated report is in
[dev-smoke-pilot-report.md](dev-smoke-pilot-report.md).
