"""``town.state_sampled``: an objective state sample for the observer (README_OBSERVER_SYSTEM §7).

Process-driven holding changes (consumption, spoilage, fees, regrowth) are not logged per holder,
so the observer reconstructs wealth, health and membership from these samples. Read-only.
"""

from __future__ import annotations

from mas.contracts.events.catalogue import (
    SampledAgent,
    SampledInstitution,
    SampledLocation,
    SampledNode,
    StateSampled,
)
from mas.contracts.events.emitted import Emitted
from mas.contracts.events.envelope import Actor
from mas.town.runtime import TownRuntime
from mas.world.state import holder

TOWN = Actor(kind="town")


def sample(rt: TownRuntime, *, with_map: bool) -> Emitted:
    st = rt.engine.state
    wt = rt.cfg.world_template
    layout = wt.layout or {}
    payload = StateSampled(
        tick=rt.tick,
        agents={
            aid: SampledAgent(
                name=a.identity.display_name,
                role=a.identity.role_ids[0],
                status=a.identity.status,
                location=a.location,
                health=round(a.health, 3),
                energy=round(a.energy, 3),
                needs={k: round(v, 3) for k, v in sorted(a.needs.items())},
                items=st.items(holder("agent", aid)),
                model_profile_id=a.identity.model_profile_id,
            )
            for aid, a in sorted(st.agents.items())
        },
        nodes={
            n.id: SampledNode(
                resource=n.resource,
                location=n.location,
                level=st.qty(holder("node", n.id), n.resource),
                capacity=n.capacity,
            )
            for n in sorted(st.nodes.values(), key=lambda n: n.id)
        },
        institutions={
            i.institution_id: SampledInstitution(
                name=i.name,
                kind=i.kind,
                status=i.status,
                members=sorted(i.members),
                treasury=st.items(holder("institution", i.institution_id)),
                offices={o: [h.agent_id] for o, h in sorted(i.offices.items())},
            )
            for i in sorted(st.institutions.values(), key=lambda i: i.institution_id)
        },
        prices={m: dict(sorted(p.items())) for m, p in sorted(st.last_prices.items())},
        rules_in_force=sum(1 for r in st.rules if r.active(st.tick)),
        locations=(
            {
                loc.id: SampledLocation(
                    kind=loc.kind,
                    x=float((layout.get(loc.id) or (0, 0))[0]),
                    y=float((layout.get(loc.id) or (0, 0))[1]),
                )
                for loc in wt.locations
            }
            if with_map
            else None
        ),
        roads=[(str(x), str(y)) for x, y, _ in wt.edges] if with_map else None,
        display_name=rt.cfg.town.display_name if with_map else None,
    )
    return Emitted("town.state_sampled", payload, actor=TOWN, visibility="observer")
