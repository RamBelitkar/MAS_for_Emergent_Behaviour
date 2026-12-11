# Governance

**Status:** Implemented (M4: proposals, every voting method, offices with terms, rules with all six effect kinds, secret ballots)

## 1. Purpose and scope

The mechanics for collective decisions: proposals, voting, offices and leadership, authority checks, and how rules and institutions change. Governance is available to agents as a set of tools; it is not imposed. Who leads, which rules exist and whether anyone governs at all are observed outcomes.

## 2. Scopes

A governance process always has a scope:
- **institution** — members of one institution decide on its charter, spending, offices, rules.
- **town** — exists only once a town-scope institution has been founded ([README_INSTITUTIONS](README_INSTITUTIONS.md) §5). Its decisions bind all residents.

Without a town-scope institution there is no town-wide authority; agents can only act individually or through voluntary groups.

## 3. Proposals

```jsonc
{
  "proposal_id": "gprop-…",
  "scope": { "kind": "institution", "id": "inst-…" },
  "author": "agent-town-a-009",
  "kind": "rule" | "amend_charter" | "assign_office" | "remove_office_holder" | "spend" | "dissolve" | "admit_member",
  "text": "Charge 1 coin per market sale to fund road repair.",
  "effect": { "rule": { "applies_to": {...}, "effect": { "kind": "fee", ... } } },
  "voting": { "method": "majority", "quorum": 0.5, "closes_at_tick": 340, "ballot": "open" | "secret" },
  "status": "open"
}
```
The voting method is always the scope's charter `decision_rule`; the proposer chooses quorum, voting period (`closes_in`, at least `min_voting_ticks`) and ballot, and the event records the effective spec. Eligible voters are fixed at creation: all members, or the current founders (`founder`), or the current office holders (`office_holder`). A proposal is decided at its closing tick, or at the next tick once every eligible voter has voted; turnout counts abstentions.

`text` is the agents' language; `effect` is the machine-readable change from the allowed kinds ([README_WORLD_ENGINE](README_WORLD_ENGINE.md) §6). The engine checks that `effect` is valid before the proposal opens.

## 4. Voting methods

| Method | Rule |
|---|---|
| `majority` | yes > no among votes cast, and turnout ≥ quorum |
| `supermajority` | yes ≥ 2/3 |
| `consensus` | no "no" votes, turnout ≥ quorum |
| `office_holder` | the holder of a named office decides |
| `founder` | founders decide |

Which methods an institution uses is in its charter (chosen by founders). Eligible voters: members at proposal creation. Agents learn of open proposals through the board/group channel and get an early decision opportunity (`wake_on: governance.proposal_created`).

**Ballots.** `open`: votes are public events visible to members, and members see the running tally. `secret`: `governance.vote_cast` has `observer` visibility, so agents and the town UI see only the final tally; individual choices stay available for research.

## 4a. Actions

Agents take part in governance through two actions (parameter models in `mas/contracts/actions.py`):

| Action | Parameters | Who |
|---|---|---|
| `governance.propose` | scope, kind, text, effect, voting spec (§3) | any eligible member of the scope |
| `governance.vote` | proposal id, choice (`yes` / `no` / `abstain`) | eligible voters while the proposal is open |

Proposal kinds: `rule`, `repeal_rule`, `amend_charter`, `assign_office`, `remove_office_holder`, `spend`, `dissolve`, `admit_member`, `expel_member`. Agents see these two actions as `proposal.make` and `proposal.vote`, scopes as `group`, and `consensus` as `no_objection` ([README_AGENT_LIFECYCLE](../02-agents/README_AGENT_LIFECYCLE.md) §3, step 1a).

Elections, recalls, charter amendments, spending and rule changes are all proposals of the matching `kind`; there are no separate actions for them.

## 5. Offices and leadership

- Offices are defined in charters with permissions (e.g. `treasury.transfer`, `rule.enforce_exemption`, `proposal.fast_track`) and terms (`term_ticks`).
- Assigned by a governance proposal (`assign_office`) — i.e. an election — or by founder rule.
- Term expiry emits `governance.office_vacated`; re-election needs a new proposal.
- Recall: `remove_office_holder` proposal.

There is no preset leader. **Informal leadership** (being followed without office) is measured through influence ([README_POWER_AND_INFLUENCE](README_POWER_AND_INFLUENCE.md)); comparing formal and informal leaders is an analysis question.

## 6. Authority checks

The engine checks every governance-related action:
- Is the actor eligible (member, office holder with permission)?
- Is the proposal open, and has the actor already voted (one vote per agent per proposal; changing vote allowed until close if `allow_revote`)?
- Does the effect stay within the scope (an institution cannot tax non-members)?
- Is the effect of an allowed kind?

## 7. Rule lifecycle

`proposal_created → votes → decided(passed|failed) → rule_enacted (active_from = now + delay) → … → rule_repealed`. Rules carry their proposal ID so every rule can be traced to who proposed and who voted for it.

Compliance: rules with `forbid`/`require` are enforced automatically (the engine rejects violating actions with `forbidden_by_rule`). Attempted violations are counted (a measure of legitimacy).

## 8. Measures for research

Number of proposals, pass rate, turnout, time to decide, vote polarisation (bimodality), bloc voting (agents always voting together), office tenure and turnover, concentration of office-holding, rule count and complexity, violations attempted per rule, whether rules favour their authors (author benefit index: change in author's wealth vs. others after enactment).

## 9. Config keys

```yaml
governance:
  enabled: true
  preset_institutions: []          # baseline: none
  allowed_methods: [majority, supermajority, consensus, office_holder, founder]
  min_voting_ticks: 12
  rule_activation_delay: 6
  allow_revote: false
  allowed_effect_kinds: [forbid, fee, tax, require, limit, reward]
  max_open_proposals_per_scope: 5
```

## 10. Events

`governance.proposal_created`, `governance.vote_cast`, `governance.proposal_decided`, `governance.office_assigned|vacated`, `governance.rule_enacted|repealed`, `governance.sanction_applied`, `governance.violation_attempted`.

## 11. Implementation notes

- `mas/world/governance.py`: `governance.propose` / `governance.vote` handlers, effect validation, enactment, the per-tick process (office terms, closing proposals).
- `mas/world/voting.py`: voting methods as pure functions (`decide`).
- `mas/world/rules.py`: rule matching and enforcement during resolution (README_WORLD_ENGINE §6).
- Authority for direct institution actions: `mas/world/institutions.py` (`may`).
- A passed proposal whose effect can no longer apply (e.g. the treasury is short) is still recorded as passed; `governance.proposal_decided.note` says why nothing changed. Enactment events follow the decision event.
- Fees, taxes and rewards emit `governance.sanction_applied` with `{kind, items}`.

## 12. Acceptance criteria

- Each voting method has unit tests on edge cases (ties, quorum not reached, revotes).
- A rule passed by an institution is enforced for its members and not for others.
- Every enacted rule links to its proposal and votes.

All met (M4); tests in `tests/unit/world/test_social.py`.

## 13. Open questions

- Should agents be able to propose free-form effects that a human reviews (richer laws) in a special condition? Default: no; only allowed effect kinds.
