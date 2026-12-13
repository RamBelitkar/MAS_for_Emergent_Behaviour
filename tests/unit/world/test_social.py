"""M4 social systems: institutions, governance, rules, relationships (README_INSTITUTIONS §11,
README_GOVERNANCE §12, README_RELATIONSHIPS §11, README_WORLD_ENGINE §6)."""

from __future__ import annotations

import pytest

from mas.contracts.actions import ActionType
from mas.world import invariants, relationships, voting
from mas.world.state import WorldRule
from tests.helpers import A1, A2, A3, A4, act, free, grant, make_engine, result, types

A = ActionType


def _ok(events):
    assert result(events)[0] == "accepted", result(events)
    return events


def _group(e, charter=None, members=(A2,), **kw):
    """A1 proposes, the others join as co-founders, A1 founds. Returns the institution id."""
    params = {"name": "River Traders", "kind": "association", "purpose": "trade", "invitees": list(members)}
    if charter is not None:
        params["charter"] = charter
    params.update(kw)
    _ok(act(e, A1, "institution.propose", **params))
    iid = max(e.state.institutions, key=lambda i: e.state.institutions[i].proposed_tick)
    for m in members:
        _ok(act(e, m, "institution.join", institution_id=iid))
    _ok(act(e, A1, "institution.found", institution_id=iid))
    return iid


def _decide(e, ticks=1):
    out = []
    for _ in range(ticks):
        out += e.advance(e.state.tick + 1)
    return out


def _propose(e, who, iid, kind, effect, **voting_spec):
    out = _ok(
        act(
            e,
            who,
            "governance.propose",
            scope={"kind": "institution", "id": iid},
            kind=kind,
            text=f"{kind} proposal",
            effect=effect,
            voting={"closes_in": 12, **voting_spec},
        )
    )
    return next(em.correlation_id for em in out if em.event_type == "governance.proposal_created")


# ---------------------------------------------------------------- institutions
def test_found_join_contribute_and_spend_by_vote():
    e = make_engine()
    _ok(act(e, A1, "institution.propose", name="Crew", kind="club", purpose="share", invitees=[A2]))
    iid = next(iter(e.state.institutions))
    assert result(act(e, A1, "institution.found", institution_id=iid)) == ("rejected", "not_permitted")
    _ok(act(e, A2, "institution.join", institution_id=iid))
    out = _ok(act(e, A1, "institution.found", institution_id=iid))
    assert "institution.founded" in types(out)
    _ok(act(e, A3, "institution.join", institution_id=iid))  # open membership by default
    assert set(e.state.institutions[iid].members) == {A1, A2, A3}

    grant(e, A3, {"food": 6})
    _ok(act(e, A3, "institution.contribute", institution_id=iid, items={"food": 4}))
    assert e.state.qty(f"institution:{iid}", "food") == 4
    # majority rule and no offices: nobody may spend directly
    out = act(e, A1, "institution.spend", institution_id=iid, to=A1, items={"food": 1})
    assert result(out) == ("rejected", "not_permitted")

    pid = _propose(e, A1, iid, "spend", {"spend": {"food": 2}, "spend_to": A1})
    for voter, choice in ((A1, "yes"), (A2, "yes"), (A3, "no")):
        _ok(act(e, voter, "governance.vote", proposal_id=pid, choice=choice))
    out = _decide(e)  # everyone voted: decided at the next tick, before the closing tick
    decided = next(em for em in out if em.event_type == "governance.proposal_decided")
    assert decided.payload.result == "passed" and decided.payload.tally == {"yes": 2, "no": 1, "abstain": 0}
    assert "institution.spending_made" in types(out)
    assert e.state.qty(f"agent:{A1}", "food") == 2 and e.state.qty(f"institution:{iid}", "food") == 2
    assert invariants.check(e.state, e.cfg) == []


def test_office_holder_with_permission_spends_others_cannot():
    e = make_engine()
    charter = {
        "offices": [{"office_id": "treasurer", "permissions": ["treasury.transfer"], "term_ticks": 30}]
    }
    iid = _group(e, charter, members=(A2, A3))
    grant(e, A2, {"coins": 10})
    _ok(act(e, A2, "institution.contribute", institution_id=iid, items={"coins": 10}))
    pid = _propose(e, A1, iid, "assign_office", {"office_id": "treasurer", "candidate_id": A2})
    for v in (A1, A2, A3):
        _ok(act(e, v, "governance.vote", proposal_id=pid, choice="yes"))
    assert "governance.office_assigned" in types(_decide(e))
    assert e.state.institutions[iid].offices["treasurer"].agent_id == A2

    out = act(e, A1, "institution.spend", institution_id=iid, to=A1, items={"coins": 3})
    assert result(out) == ("rejected", "not_permitted")  # an office holds the permission
    _ok(act(e, A2, "institution.spend", institution_id=iid, to=A3, items={"coins": 3}))
    assert e.state.qty(f"agent:{A3}", "coins") == 3

    e.advance(e.state.tick + 31)  # term ends
    assert "treasurer" not in e.state.institutions[iid].offices
    out = act(e, A2, "institution.spend", institution_id=iid, to=A3, items={"coins": 1})
    assert result(out) == ("rejected", "not_permitted")


def test_founder_rule_lets_founders_act_and_dissolution_conserves_items():
    e = make_engine()
    iid = _group(e, {"decision_rule": "founder"}, members=(A2,))
    _ok(act(e, A3, "institution.join", institution_id=iid))
    grant(e, A2, {"wood": 6})
    grant(e, A3, {"wood": 3, "coins": 1})
    _ok(act(e, A2, "institution.contribute", institution_id=iid, items={"wood": 6}))
    _ok(act(e, A3, "institution.contribute", institution_id=iid, items={"wood": 3, "coins": 1}))
    assert result(act(e, A3, "institution.dissolve", institution_id=iid)) == ("rejected", "not_permitted")
    out = _ok(act(e, A1, "institution.dissolve", institution_id=iid))
    dissolved = next(em for em in out if em.event_type == "institution.dissolved")
    shares = {t.to_id: t.items for t in dissolved.payload.distribution}
    # per resource, pro rata to units contributed (A2 6, A3 4, A1 none; largest remainder)
    assert shares[A2] == {"coins": 1, "wood": 5} and shares[A3] == {"wood": 4} and A1 not in shares
    assert e.state.items(f"institution:{iid}") == {}
    assert invariants.check(e.state, e.cfg) == []


def test_membership_by_invitation_and_by_vote():
    e = make_engine()
    iid = _group(e, {"membership": "invite"})
    assert result(act(e, A3, "institution.join", institution_id=iid)) == ("rejected", "not_permitted")
    _ok(act(e, A2, "institution.invite", institution_id=iid, agent_id=A3))
    _ok(act(e, A3, "institution.join", institution_id=iid))

    e2 = make_engine()
    vid = _group(e2, {"membership": "vote"})
    _ok(act(e2, A3, "institution.join", institution_id=vid))  # an application
    assert A3 in e2.state.institutions[vid].applicants and A3 not in e2.state.institutions[vid].members
    pid = _propose(e2, A1, vid, "admit_member", {"member_id": A3})
    for v in (A1, A2):
        _ok(act(e2, v, "governance.vote", proposal_id=pid, choice="yes"))
    assert "institution.member_joined" in types(_decide(e2))
    pid = _propose(e2, A1, vid, "expel_member", {"member_id": A3})
    for v in (A1, A2, A3):
        _ok(act(e2, v, "governance.vote", proposal_id=pid, choice="yes" if v != A3 else "no"))
    assert "institution.member_expelled" in types(_decide(e2))


def test_dues_arrears_and_forming_groups_lapse():
    e = make_engine()
    iid = _group(e, {"dues": {"coins": 1}, "dues_period_ticks": 5})
    grant(e, A1, {"coins": 3})
    out = _decide(e, 5)
    assert "institution.contribution_made" in types(out)
    inst = e.state.institutions[iid]
    assert e.state.qty(f"institution:{iid}", "coins") == 1 and inst.members[A2].dues_arrears == 1

    _ok(act(e, A3, "institution.propose", name="Late", kind="club", purpose="p", invitees=[A4]))
    late = next(i for i, x in e.state.institutions.items() if x.name == "Late")
    out = _decide(e, 2 * e.tpd + 1)
    assert e.state.institutions[late].status == "dissolved" and "institution.dissolved" in types(out)


def test_town_scope_needs_quorum_of_residents():
    e = make_engine()  # 4 residents, quorum 0.5 -> 2 founders; min_founders 2
    _ok(
        act(
            e,
            A1,
            "institution.propose",
            name="Town",
            kind="council",
            purpose="p",
            scope="town",
            invitees=[A2],
        )
    )
    iid = next(iter(e.state.institutions))
    second = act(e, A3, "institution.propose", name="Other", kind="council", purpose="p", scope="town")
    assert result(second) == ("rejected", "not_permitted")
    _ok(act(e, A2, "institution.join", institution_id=iid))
    _ok(act(e, A1, "institution.found", institution_id=iid))
    assert e.state.institutions[iid].scope == "town"


def test_permitted_actions_follow_the_agents_situation():
    e = make_engine()
    first = set(e.permitted_actions(A1))
    assert (
        A.INSTITUTION_PROPOSE in first
        and A.GOVERNANCE_PROPOSE not in first
        and A.INSTITUTION_JOIN not in first
    )
    iid = _group(e)
    mine = set(e.permitted_actions(A1))
    assert {A.INSTITUTION_CONTRIBUTE, A.INSTITUTION_LEAVE, A.GOVERNANCE_PROPOSE} <= mine
    assert A.INSTITUTION_SPEND not in mine
    assert A.INSTITUTION_JOIN in set(e.permitted_actions(A3))
    _propose(e, A1, iid, "dissolve", {})
    assert A.GOVERNANCE_VOTE in set(e.permitted_actions(A2))
    assert A.GOVERNANCE_VOTE not in set(e.permitted_actions(A3))


# ---------------------------------------------------------------- governance
@pytest.mark.parametrize(
    ("method", "eligible", "votes", "quorum", "expected"),
    [
        ("majority", 4, {"a": "yes", "b": "no"}, 0.5, "failed"),  # tie
        ("majority", 4, {"a": "yes", "b": "yes", "c": "no"}, 0.5, "passed"),
        ("majority", 4, {"a": "yes"}, 0.5, "no_quorum"),
        ("majority", 4, {"a": "yes", "b": "abstain"}, 0.5, "passed"),  # abstention counts for turnout
        ("majority", 2, {}, 0.0, "no_quorum"),
        ("supermajority", 3, {"a": "yes", "b": "yes", "c": "no"}, 0.5, "passed"),
        ("supermajority", 4, {"a": "yes", "b": "no", "c": "abstain"}, 0.5, "failed"),
        ("consensus", 3, {"a": "yes", "b": "yes", "c": "abstain"}, 0.5, "passed"),
        ("consensus", 3, {"a": "yes", "b": "yes", "c": "no"}, 0.5, "failed"),
        ("founder", 1, {"a": "yes"}, 1.0, "passed"),
        ("office_holder", 0, {}, 0.0, "failed"),
    ],
)
def test_voting_methods(method, eligible, votes, quorum, expected):
    assert voting.decide(method, eligible, votes, quorum)[0] == expected


def test_one_vote_each_unless_revote_allowed_and_only_eligible_voters():
    e = make_engine()
    iid = _group(e)
    pid = _propose(e, A1, iid, "dissolve", {})
    _ok(act(e, A1, "governance.vote", proposal_id=pid, choice="no"))
    assert result(act(e, A1, "governance.vote", proposal_id=pid, choice="yes")) == (
        "rejected",
        "not_permitted",
    )
    assert result(act(e, A3, "governance.vote", proposal_id=pid, choice="yes")) == (
        "rejected",
        "not_permitted",
    )
    e2 = make_engine(**{"governance.allow_revote": True})
    iid2 = _group(e2)
    pid2 = _propose(e2, A1, iid2, "dissolve", {})
    _ok(act(e2, A1, "governance.vote", proposal_id=pid2, choice="no"))
    _ok(act(e2, A1, "governance.vote", proposal_id=pid2, choice="yes"))
    assert e2.state.gov_proposals[pid2].votes[A1] == "yes"


def test_proposal_closes_at_its_tick_and_invalid_effects_are_refused():
    e = make_engine()
    iid = _group(e, members=(A2, A3))
    bad = act(
        e,
        A1,
        "governance.propose",
        scope={"kind": "institution", "id": iid},
        kind="assign_office",
        text="x",
        effect={"office_id": "mayor", "candidate_id": A1},
    )
    assert result(bad) == ("rejected", "invalid_parameters")  # the charter has no such office
    outsider = act(
        e,
        A4,
        "governance.propose",
        scope={"kind": "institution", "id": iid},
        kind="dissolve",
        text="x",
        effect={},
    )
    assert result(outsider) == ("rejected", "not_permitted")
    pid = _propose(e, A1, iid, "dissolve", {}, quorum=0.9)
    _ok(act(e, A1, "governance.vote", proposal_id=pid, choice="yes"))
    closes = e.state.gov_proposals[pid].closes_at_tick
    assert closes - e.state.tick >= e.cfg.governance.min_voting_ticks
    assert not any(
        em.event_type == "governance.proposal_decided" for em in _decide(e, closes - e.state.tick - 1)
    )
    out = _decide(e)
    assert (
        next(em for em in out if em.event_type == "governance.proposal_decided").payload.result == "no_quorum"
    )
    assert e.state.institutions[iid].status == "active"


def test_rule_enacted_links_to_proposal_and_applies_to_members_only():
    e = make_engine()
    iid = _group(e)
    rule = {
        "applies_to": {"action_type": "rest"},
        "effect": {"kind": "fee", "resource": "coins", "amount": 1},
    }
    pid = _propose(e, A1, iid, "rule", {"rule": rule})
    for v in (A1, A2):
        _ok(act(e, v, "governance.vote", proposal_id=pid, choice="yes"))
    out = _decide(e)
    enacted = next(em for em in out if em.event_type == "governance.rule_enacted")
    assert enacted.payload.proposal_id == pid
    wr = next(r for r in e.state.rules if r.rule_id == enacted.payload.rule_id)
    assert wr.source == f"governance:{pid}" and wr.reach == "members"
    assert e.state.gov_proposals[pid].votes == {A1: "yes", A2: "yes"}  # who voted for it

    e.state.tick = wr.active_from_tick
    grant(e, A1, {"coins": 2})
    out = _ok(act(e, A1, "rest", ticks=1))
    assert "governance.sanction_applied" in types(out) and e.state.qty(f"agent:{A1}", "coins") == 1
    assert e.state.qty(f"institution:{iid}", "coins") == 1
    out = act(e, A2, "rest", ticks=1)  # a member without coins cannot pay
    assert result(out) == ("rejected", "insufficient_resources")
    _ok(act(e, A3, "rest", ticks=1))  # not a member: the rule does not reach A3
    free(e, A1, A3)
    assert invariants.check(e.state, e.cfg) == []


def _rule(iid, kind, reach="members", **kw):
    fields = {"to": iid, "scope_id": iid, "reach": reach}
    fields.update(kw)
    return WorldRule(rule_id="rule-01JF3ZQ8K7N2FW9P3GXAQ4HYBR", kind=kind, **fields)


def test_forbid_require_limit_tax_and_reward_rules():
    e = make_engine()
    iid = _group(e)
    e.state.rules.append(_rule(iid, "forbid", action_type="explore", text="no exploring"))
    out = act(e, A1, "explore")
    assert result(out) == ("rejected", "forbidden_by_rule") and "governance.violation_attempted" in types(out)
    e.state.rules.clear()

    e.state.rules.append(_rule(iid, "require", reach="town", action_type="research"))
    assert result(act(e, A3, "research", topic="x")) == ("rejected", "forbidden_by_rule")
    _ok(act(e, A1, "research", topic="x"))
    free(e, A1)
    e.state.rules.clear()

    e.state.rules.append(_rule(iid, "limit", action_type="rest", amount=1, period_ticks=10))
    _ok(act(e, A1, "rest", ticks=1))
    free(e, A1)
    assert result(act(e, A1, "rest", ticks=1)) == ("rejected", "forbidden_by_rule")
    e.state.rules.clear()

    e.state.rules.append(
        _rule(iid, "tax", reach="town", action_type="trade.accept", effect_resource="wood", percent=50)
    )
    grant(e, A1, {"wood": 5})
    tx = next(
        em.correlation_id
        for em in act(e, A1, "trade.propose", to=A3, offer={"wood": 5}, request={})
        if em.event_type == "trade.proposal_sent"
    )
    _ok(act(e, A3, "trade.accept", tx_id=tx))  # A3 gains 5 wood; 50% rounded down goes to the store
    assert e.state.qty(f"agent:{A3}", "wood") == 3 and e.state.qty(f"institution:{iid}", "wood") == 2
    e.state.rules.clear()
    e.state.rules.append(_rule(iid, "reward", action_type="eat", effect_resource="coins", amount=2))
    grant(e, A1, {"coins": 2, "food": 1})
    _ok(act(e, A1, "institution.contribute", institution_id=iid, items={"coins": 2}))
    out = _ok(act(e, A1, "eat", resource="food", qty=1))
    assert e.state.qty(f"agent:{A1}", "coins") == 2 and "governance.sanction_applied" in types(out)
    assert invariants.check(e.state, e.cfg) == []


def test_group_channel_reaches_members_only():
    e = make_engine()
    iid = _group(e)
    _ok(act(e, A1, "communication.send", channel="group", recipients=[iid], text="meet at noon"))
    assert [m.text for m in e.state.agents[A2].inbox] == ["meet at noon"]
    assert e.state.agents[A3].inbox == []
    out = act(e, A3, "communication.send", channel="group", recipients=[iid], text="hello")
    assert result(out) == ("rejected", "not_permitted")


# ---------------------------------------------------------------- relationships and observation
def test_relationship_counters_come_from_events_only():
    e = make_engine()
    log = e.advance(1)  # agents at the same place become acquainted
    assert "relationship.acquainted" in types(log)
    grant(e, A1, {"wood": 5})
    grant(e, A2, {"food": 5})
    log += _ok(act(e, A1, "communication.send", channel="direct", recipients=[A2], text="hi"))
    log += _ok(act(e, A1, "give", to=A2, items={"wood": 1}))
    tx = next(
        em.correlation_id
        for em in act(e, A1, "trade.propose", to=A2, offer={"wood": 1}, request={"food": 1})
        if em.event_type == "trade.proposal_sent"
    )
    log += _ok(act(e, A2, "trade.accept", tx_id=tx))
    log += _ok(act(e, A2, "commitment.make", to=A1, description="wood", due_tick=e.state.tick + 1))
    log += e.advance(e.state.tick + 2)  # the promise is broken
    rec = e.state.relations[A1][A2]
    assert (rec.messages_sent, rec.gifts_given, rec.trades_completed, rec.promises_broken_by_other) == (
        1,
        1,
        1,
        1,
    )
    assert relationships.reliability(rec) == pytest.approx(1 / 3)
    assert any(
        em.event_type == "relationship.updated" and em.payload.dimension == "reliability" for em in log
    )
    rebuilt = relationships.recompute(
        e.state, [em for em in log if em.event_type != "relationship.acquainted"]
    )
    for a, row in rebuilt.items():
        for b, counts in row.items():
            stored = e.state.relations[a][b]
            assert counts == {c: getattr(stored, c) for c in relationships.COUNTERS}


def test_observation_shows_groups_proposals_rules_and_own_record():
    e = make_engine()
    iid = _group(e, {"offices": [{"office_id": "keeper", "permissions": ["treasury.transfer"]}]})
    _propose(e, A1, iid, "assign_office", {"office_id": "keeper", "candidate_id": A2})
    _ok(act(e, A1, "communication.send", channel="direct", recipients=[A2], text="hi"))
    obs = e.observe(A2)
    g = next(g for g in obs.groups if g.group_id == iid)
    assert g.you == "founder" and g.members == [A1, A2] and g.offices == {"keeper": None}
    assert obs.open_proposals and obs.open_proposals[0].can_vote
    assert obs.open_proposals[0].proposal_id in obs.evidence_ids()
    assert any("1 interactions" in line for line in obs.relationship_record)
    outsider = e.observe(A3)
    og = next(g for g in outsider.groups if g.group_id == iid)
    assert og.you is None and og.members == [] and og.treasury == {} and outsider.open_proposals == []
