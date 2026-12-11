"""Which towns a town may talk to (README_DISTRIBUTED_ARCHITECTURE §6).

Topology is an experimental variable: ``none``, ``line``, ``ring``, ``full_mesh``, ``star`` or an
explicit edge list. Line and ring follow the sorted town ids. Only towns listed in ``peers``
(with a key) can be neighbours. Towns that are not linked exchange nothing at all.
"""

from __future__ import annotations

from mas.contracts.config.sections import NetworkSection, StarTopology


def neighbours(town_id: str, net: NetworkSection | None) -> list[str]:
    if net is None:
        return []
    peers = {p.town_id for p in net.peers} - {town_id}
    topo = net.topology
    everyone = sorted(peers | {town_id})
    i = everyone.index(town_id)
    out: set[str]
    if topo == "none":
        out = set()
    elif topo == "full_mesh":
        out = set(peers)
    elif topo in ("line", "ring"):
        out = {everyone[j] for j in (i - 1, i + 1) if 0 <= j < len(everyone)}
        if topo == "ring" and len(everyone) > 2:
            out |= {everyone[(i - 1) % len(everyone)], everyone[(i + 1) % len(everyone)]}
    elif isinstance(topo, StarTopology):
        out = set(peers) if town_id == topo.centre else {topo.centre}
    elif isinstance(topo, list):
        out = {b if a == town_id else a for a, b in topo if town_id in (a, b)}
    else:
        raise ValueError(f"unknown topology {topo!r}")
    return sorted((out & peers) - {town_id})
