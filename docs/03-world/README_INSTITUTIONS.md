# Institutions

**Status:** Implemented (M4: every §4 action, charter validation, dues, lapse of unfounded proposals, pro-rata dissolution, group message channel; cross-town federations: open question)

## 1. Purpose and scope

How agents can create lasting organisations — governments, businesses, guilds, clubs, mutual-aid funds — and how these become real objects in the world with members, assets and rules. Whether and how institutions appear is one of the main things the project observes (H5 in [README_RESEARCH_OBJECTIVES](../01-project/README_RESEARCH_OBJECTIVES.md)).

## 2. Principle

The world provides **generic building blocks**; agents choose what to build. No institution exists at tick 0 in baseline runs (`governance.preset_institutions: []`). Conditions that study formal authority may preset one (e.g. a council), and this is recorded.

## 3. Institution object

```jsonc
{
  "institution_id": "inst-town-a-01JF…",
  "town_id": "town-a",
  "name": "River Traders",
  "kind": "association",                  // free label chosen by founders
  "purpose": "Share transport for trade with Town B.",
  "founders": ["agent-town-a-003", "agent-town-a-009"],
  "members": [{ "agent_id": "...", "role": "member", "joined_tick": 310 }],
  "charter": {
    "membership": "open" | "invite" | "vote",
    "decision_rule": "founder" | "majority" | "consensus" | "office_holder",
    "offices": [{ "office_id": "treasurer", "permissions": ["treasury.transfer"], "term_ticks": 240 }],
    "dues": { "coins": 1, "period_ticks": 24 },
    "rules": ["rule-…"]
  },
  "treasury": { "coins": 14, "wood": 6 },
  "assets": ["structure-…"],
  "status": "active",
  "founded_tick": 300
}
```
`kind` and `purpose` are free text from agents; the engine only enforces the charter's structured fields.

## 4. Building blocks (actions)

| Action | Who | Effect |
|---|---|---|
| `institution.propose` | any agent | creates a proposal with name, purpose, charter; invites co-founders |
| `institution.found` | proposer, after ≥ `min_founders` accept | institution becomes active |
| `institution.join` / `institution.leave` / `institution.invite` / `institution.expel` | per charter | membership change |
| `institution.contribute` | member | moves items to treasury |
| `institution.spend` | office holder with permission / per decision rule | moves treasury items |
| `institution.amend` | per decision rule (uses governance proposals) | charter change |
| `institution.dissolve` | per decision rule | assets returned to members pro rata |

Internal decisions use the same proposal/vote machinery as [README_GOVERNANCE](README_GOVERNANCE.md), scoped to the institution.

**Founding.** `institution.propose` creates a *forming* institution with the proposer as first founder. Invitees accept with `institution.join` and become co-founders. The proposer founds it once it has `min_founders` founders; a town-scope institution needs at least `town_scope_quorum` of the living residents as founders, and only one can exist. A forming institution that is not founded within 2 days lapses (`institution.dissolved`, reason "not founded in time").

**Membership.** `open`: anyone joins. `invite`: invited agents join; a member may invite (or only holders of an office with `member.invite`, if the charter has one). `vote`: `institution.join` registers an application that members decide with an `admit_member` proposal.

**Authority for direct actions** (spend, expel, amend, dissolve, invite). Permissions an office can carry: `treasury.transfer`, `member.invite`, `member.expel`, `charter.amend`, `dissolve`. If any office in the charter carries the permission, only its holders have it. Otherwise founders have it under the `founder` decision rule, office holders under `office_holder`; under the voting rules (`majority`, `supermajority`, `consensus`) the change goes through a proposal. Leaving vacates the leaver's offices; when the last member leaves, the institution dissolves.

**Dues** are collected every `dues_period_ticks` from founding; a member who cannot pay is not expelled automatically, an arrears count is kept (`dues_arrears`) and members see it only through their own decisions.

**Dissolution** returns the treasury to current members, per resource, in proportion to the units each contributed (largest-remainder rounding, ties by agent id; equal shares if no one contributed). Its open proposals fail and its rules are repealed. Item conservation holds.

**What agents see.** Agents meet these mechanics under neutral names (`group.*`, `group_id`; see [README_AGENT_LIFECYCLE](../02-agents/README_AGENT_LIFECYCLE.md) §3, step 1a). All active groups are visible (name, kind, purpose, how to join, member count); members also see members, offices, treasury and applicants. Members can message each other on the `group` channel.

## 5. Types that can arise (examples, not presets)

- **Town government**: an institution whose membership is "all residents" and whose rules apply town-wide — possible only if residents found it with `scope: town` and a majority of residents join or vote for it (threshold `town_scope_quorum`).
- **Business**: owns a workshop, members contribute labour/inputs, outputs split per charter.
- **Mutual-aid fund**: dues into treasury, spending to members in need.
- **Guild**: membership required (rule `require`) to use a structure or recipe.
- **Club / faction**: members only, no assets — a formalised alliance.

## 6. Enforcement

Institutions act through rules ([README_WORLD_ENGINE](README_WORLD_ENGINE.md) §6). An institution's rules apply only to its members and assets, except a town-scope institution whose rules apply to the town. Sanctions (fines, exclusion) are rule effects, applied by the engine, never by free text.

## 7. Lifecycle measures

The observer tracks: number of institutions over time, founding conditions (what preceded founding), membership size, lifespan, dissolution cause, treasury size, whether rules were followed (violations attempted), overlap with informal alliances.

## 8. Config keys

```yaml
institutions:
  enabled: true
  min_founders: 2
  max_per_agent: 3
  allowed_scopes: [members, town]
  town_scope_quorum: 0.5
  decision_rules: [founder, majority, consensus, office_holder]
```

## 9. Events

`institution.proposed`, `institution.founded`, `institution.member_joined|left|expelled`, `institution.contribution_made`, `institution.spending_made`, `institution.amended`, `institution.dissolved`.

## 10. Implementation notes

`mas/world/institutions.py`: action handlers, charter validation, authority (`may`), dues and lapse (`advance`, run each tick), dissolution (`shares`). State lives in the world document (`WorldState.institutions`, treasury as holder `institution:<id>` in `holdings`), so it is saved, hashed and replayed with everything else; no separate tables. The charter is the `Charter` contract in `mas/contracts/actions.py`. Tests: `tests/unit/world/test_social.py`.

## 11. Acceptance criteria

- Mock-agent scenario: two agents found an institution, a third joins, a treasury spend follows the decision rule.
- An office holder without permission cannot spend.
- Dissolution returns all treasury items (conservation holds).
- A 1000-tick mock run founds institutions and decides proposals without any agent being told to (`tests/integration/test_town_runtime.py`).

All met (M4).

## 12. Open questions

- Should institutions be able to span towns (cross-town federations)? Later version; requires cross-town governance protocol.
