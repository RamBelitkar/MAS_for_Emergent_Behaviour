"""Town-side mitigation handler (README_MITIGATION_ENGINE §4-5): the second half of the double opt-in.

The observer link hands over intervention frames whose signature it has checked against the
observer's key. This handler accepts one only if the town's config lists its type in
``mitigation.allowed_types`` (empty by default, so a town rejects everything unless the
experiment condition opts in) and the type is implemented; accepted interventions are applied by
the World Engine at the start of the next tick (actor ``mitigation``). Every decision is an event
in the town's own log: ``mitigation.intervention_applied`` or ``mitigation.intervention_rejected``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from mas.contracts.events.catalogue import InterventionRejected
from mas.contracts.events.emitted import Emitted
from mas.world.mitigation import IMPLEMENTED, MITIGATION, InterventionError, InterventionRequest

if TYPE_CHECKING:
    from mas.town.runtime import TownRuntime

MAX_QUEUED = 16


class MitigationHandler:
    def __init__(self, rt: TownRuntime) -> None:
        self.rt = rt
        self.allowed = set(rt.cfg.mitigation.allowed_types)
        self.queue: list[InterventionRequest] = []
        self.seen: set[str] = set()

    def _reject(self, frame: dict[str, Any], reason: str, detail: str | None = None) -> tuple[bool, str]:
        self.rt.alerts.append(
            Emitted(
                "mitigation.intervention_rejected",
                InterventionRejected(
                    intervention_id=str(frame.get("intervention_id"))[:80]
                    if frame.get("intervention_id")
                    else None,
                    intervention_type=str(frame.get("intervention_type", "?"))[:40],
                    policy_rule=str(frame.get("policy_rule"))[:80] if frame.get("policy_rule") else None,
                    reason=reason,  # type: ignore[arg-type]
                    detail=detail[:200] if detail else None,
                ),
                actor=MITIGATION,
                visibility="observer",
            )
        )
        return False, reason

    def submit(self, frame: dict[str, Any]) -> tuple[bool, str]:
        """An intervention from the (already authenticated) observer. Returns (accepted, reason)."""
        if not self.allowed:
            return self._reject(frame, "not_allowed", "mitigation.allowed_types is empty in this town")
        kind = frame.get("intervention_type")
        if kind not in self.allowed:
            return self._reject(frame, "type_not_allowed", f"{kind} is not in mitigation.allowed_types")
        if kind not in IMPLEMENTED:
            return self._reject(frame, "not_implemented", f"{kind} is not implemented")
        try:
            req = InterventionRequest.model_validate(
                {
                    k: frame.get(k)
                    for k in ("intervention_id", "intervention_type", "policy_rule", "trigger", "parameters")
                    if frame.get(k) is not None
                }
            )
        except ValidationError as exc:
            return self._reject(frame, "invalid", str(exc.errors()[0].get("msg", "invalid")))
        if req.intervention_id in self.seen:
            return True, "duplicate"  # resent by the observer: already queued or applied
        if len(self.queue) >= MAX_QUEUED:
            return self._reject(frame, "not_applicable", "too many interventions waiting")
        self.seen.add(req.intervention_id)
        self.queue.append(req)
        return True, "queued"

    def apply_due(self) -> list[Emitted]:
        """Called by the runtime at the start of a tick, after world processes and network input."""
        out: list[Emitted] = []
        queue, self.queue = self.queue, []
        for req in queue:
            try:
                out += self.rt.engine.intervene(req)
            except InterventionError as exc:
                self.rt.engine.take()
                self._reject(req.model_dump(), "not_applicable", str(exc))
        return out
