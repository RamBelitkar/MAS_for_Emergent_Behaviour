"""Load, merge, validate and hash configurations (docs/07-operations/README_CONFIGURATION.md).

Precedence (later wins):
  1. defaults in the pydantic models
  2. configs/simulation/default.yaml (or the experiment's base.simulation)
  3. files the town references: world template, economy resources, economy recipes, population
  4. the town file
  5. experiment condition overrides (dotted keys; ``towns.<town_id>.`` prefix = one town only)
  6. ``--set key=value`` (development; recorded in the manifest)

Every error names the file and line that set the offending value.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from mas.contracts.config import ExperimentConfig, ModelProfile, ObserverConfig, TownConfig
from mas.contracts.config.sections import EconomySection, StarTopology

DEFAULT_ROOT = Path("configs")
DEFAULT_SIMULATION = "simulation/default.yaml"

Path_ = tuple[str | int, ...]


class ConfigError(Exception):
    """One or more configuration problems, each as ``source: path: message``."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = list(problems)
        super().__init__("\n".join(self.problems))


# ---------------------------------------------------------------- reading YAML with line numbers
@dataclass
class Layer:
    source: str
    data: dict[str, Any]
    lines: dict[Path_, int] = field(default_factory=dict)

    def where(self, path: Path_) -> str:
        line = self.lines.get(path)
        return f"{self.source}:{line}" if line else self.source


def _walk_lines(node: yaml.Node, path: Path_, out: dict[Path_, int]) -> None:
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            key = key_node.value
            sub = (*path, key)
            out[sub] = key_node.start_mark.line + 1
            _walk_lines(value_node, sub, out)
    elif isinstance(node, yaml.SequenceNode):
        for i, item in enumerate(node.value):
            sub = (*path, i)
            out[sub] = item.start_mark.line + 1
            _walk_lines(item, sub, out)


def read_yaml(path: Path) -> Layer:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError([f"{path}: file not found"]) from None
    try:
        data = yaml.safe_load(text)
        node = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as exc:
        raise ConfigError([f"{path}: invalid YAML: {exc}"]) from None
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ConfigError([f"{path}: top level must be a mapping"])
    lines: dict[Path_, int] = {}
    if node is not None:
        _walk_lines(node, (), lines)
    return Layer(str(path), data, lines)


def dotted_to_nested(overrides: Mapping[str, Any]) -> dict[str, Any]:
    nested: dict[str, Any] = {}
    for key, value in overrides.items():
        parts = key.split(".")
        cur = nested
        for part in parts[:-1]:
            nxt = cur.setdefault(part, {})
            if not isinstance(nxt, dict):
                raise ConfigError([f"override {key!r}: {part!r} is both a value and a section"])
            cur = nxt
        cur[parts[-1]] = value
    return nested


def parse_set(items: Iterable[str]) -> dict[str, Any]:
    """``["a.b=3", "c=[1, 2]"]`` -> ``{"a.b": 3, "c": [1, 2]}`` (values parsed as YAML)."""
    out: dict[str, Any] = {}
    for item in items:
        key, sep, raw = item.partition("=")
        if not sep or not key:
            raise ConfigError([f"--set {item!r}: expected key=value"])
        out[key.strip()] = yaml.safe_load(raw)
    return out


# ---------------------------------------------------------------- merging with provenance
@dataclass
class Merged:
    data: dict[str, Any] = field(default_factory=dict)
    provenance: dict[Path_, str] = field(default_factory=dict)

    def add(self, layer: Layer) -> None:
        self._merge(self.data, layer.data, (), layer)

    def _record(self, value: Any, path: Path_, layer: Layer) -> None:
        for key in [p for p in self.provenance if p[: len(path)] == path and len(p) > len(path)]:
            del self.provenance[key]
        self.provenance[path] = layer.where(path)
        if isinstance(value, dict):
            for k, v in value.items():
                self._record(v, (*path, k), layer)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                self._record(v, (*path, i), layer)

    def _merge(self, target: dict[str, Any], incoming: Mapping[str, Any], path: Path_, layer: Layer) -> None:
        for key, value in incoming.items():
            sub = (*path, key)
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                self.provenance.setdefault(sub, layer.where(sub))
                self._merge(target[key], value, sub, layer)
            else:
                target[key] = copy.deepcopy(value)
                self._record(value, sub, layer)

    def where(self, loc: Iterable[str | int]) -> str:
        """Source (``file:line``) of the longest prefix of ``loc`` set by any layer."""
        best = "(default)"
        prefix: Path_ = ()
        for part in loc:
            prefix = (*prefix, part)
            if prefix in self.provenance:
                best = self.provenance[prefix]
        return best


def _get(data: Mapping[str, Any], dotted: str, default: Any = None) -> Any:
    cur: Any = data
    for part in dotted.split("."):
        if not isinstance(cur, Mapping) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _problems(exc: ValidationError, merged: Merged) -> list[str]:
    problems = []
    for err in exc.errors():
        loc = [p for p in err["loc"] if isinstance(p, (str, int))]
        dotted = ".".join(str(p) for p in loc) or "(top level)"
        msg = err["msg"]
        if err["type"] == "extra_forbidden":
            msg = "unknown key"
        problems.append(f"{merged.where(loc)}: {dotted}: {msg}")
    return problems


# ---------------------------------------------------------------- hashing / redaction / diff
def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def config_hash(config: TownConfig) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(config.model_dump(mode="json")).encode()).hexdigest()


_SECRET_KEY = re.compile(r"(password|secret|token|api_key|private_key)$", re.IGNORECASE)


def redact(data: Any) -> Any:
    """Copy of ``data`` with secret-looking values replaced by ``***``.

    Keys ending in ``_env`` hold variable names, not secrets, and are kept.
    """
    if isinstance(data, dict):
        return {
            k: ("***" if isinstance(k, str) and _SECRET_KEY.search(k) and v is not None else redact(v))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [redact(v) for v in data]
    return data


def flatten(data: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(data, dict):
        out: dict[str, Any] = {}
        for k, v in data.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        return out
    return {prefix: data}


def diff(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[tuple[str, Any, Any]]:
    fa, fb = flatten(dict(a)), flatten(dict(b))
    return [(k, fa.get(k), fb.get(k)) for k in sorted(set(fa) | set(fb)) if fa.get(k) != fb.get(k)]


# ---------------------------------------------------------------- town resolution
@dataclass
class ResolvedTown:
    config: TownConfig
    hash: str
    sources: list[str]
    overrides: dict[str, Any]

    def dump(self) -> dict[str, Any]:
        result: dict[str, Any] = redact(self.config.model_dump(mode="json"))
        return result


def _load_profiles(ids: set[str], root: Path) -> dict[str, ModelProfile]:
    profiles: dict[str, ModelProfile] = {}
    pending = sorted(ids)
    problems: list[str] = []
    while pending:
        pid = pending.pop()
        if pid in profiles:
            continue
        path = root / "model_profiles" / f"{pid}.yaml"
        if not path.exists():
            problems.append(f"{path}: model profile {pid!r} is referenced but the file does not exist")
            continue
        layer = read_yaml(path)
        extra = set(layer.data) - {"model_profile"}
        if extra:
            problems.append(f"{path}: unknown top-level keys {sorted(extra)} (expected 'model_profile')")
            continue
        merged = Merged()
        merged.add(Layer(layer.source, layer.data, layer.lines))
        try:
            profile = ModelProfile.model_validate(layer.data.get("model_profile", {}))
        except ValidationError as exc:
            problems.extend(_problems_prefixed(exc, merged, "model_profile"))
            continue
        if profile.id != pid:
            problems.append(f"{path}: profile id {profile.id!r} does not match file name {pid!r}")
            continue
        profiles[pid] = profile
        if profile.fallback_profile:
            pending.append(profile.fallback_profile)
    if problems:
        raise ConfigError(problems)
    return profiles


def _problems_prefixed(exc: ValidationError, merged: Merged, prefix: str) -> list[str]:
    problems = []
    for err in exc.errors():
        loc = [prefix, *[p for p in err["loc"] if isinstance(p, (str, int))]]
        msg = "unknown key" if err["type"] == "extra_forbidden" else err["msg"]
        problems.append(f"{merged.where(loc)}: {'.'.join(map(str, loc))}: {msg}")
    return problems


def _check_profile_roles(cfg: TownConfig) -> list[str]:
    problems = []
    for pid in sorted(cfg.population.model_assignment.profile_ids()):
        role = cfg.model_profiles[pid].role
        if role != "decision":
            problems.append(
                f"population.model_assignment: profile {pid!r} has role {role!r}, needs 'decision'"
            )
    if cfg.memory.embedding_profile:
        role = cfg.model_profiles[cfg.memory.embedding_profile].role
        if role != "embedding":
            problems.append(f"memory.embedding_profile {cfg.memory.embedding_profile!r} has role {role!r}")
    return problems


def load_town(
    town_file: Path | str,
    *,
    root: Path | str = DEFAULT_ROOT,
    simulation_file: str | None = None,
    overrides: Mapping[str, Any] | None = None,
    sets: Mapping[str, Any] | None = None,
    override_source: str = "override",
) -> ResolvedTown:
    """Resolve one town's configuration from its town file."""
    root = Path(root)
    town_layer = read_yaml(Path(town_file))
    sim_path = root / (simulation_file or DEFAULT_SIMULATION)
    sim_layer = read_yaml(sim_path) if (simulation_file or sim_path.exists()) else None
    override_layer = Layer(f"<{override_source}>", dotted_to_nested(overrides or {}))
    set_layer = Layer("<--set>", dotted_to_nested(sets or {}))

    # first pass: find the files the town refers to
    pre = Merged()
    for layer in (sim_layer, town_layer, override_layer, set_layer):
        if layer:
            pre.add(layer)
    economy_defaults = EconomySection()
    refs = [
        ("town.world_template", _get(pre.data, "town.world_template")),
        ("economy.resources_file", _get(pre.data, "economy.resources_file", economy_defaults.resources_file)),
        ("economy.recipes_file", _get(pre.data, "economy.recipes_file", economy_defaults.recipes_file)),
        ("town.population", _get(pre.data, "town.population")),
    ]
    includes: list[Layer] = []
    problems: list[str] = []
    for key, ref in refs:
        if ref is None:
            continue  # missing required ref is reported by validation
        if not isinstance(ref, str):
            problems.append(f"{pre.where(key.split('.'))}: {key}: must be a path relative to {root}")
            continue
        try:
            includes.append(read_yaml(root / ref))
        except ConfigError as exc:
            problems.extend(f"{pre.where(key.split('.'))}: {key}: {p}" for p in exc.problems)
    if problems:
        raise ConfigError(problems)

    merged = Merged()
    layers = [sim_layer, *includes, town_layer, override_layer, set_layer]
    for layer in layers:
        if layer:
            merged.add(layer)
    try:
        cfg = TownConfig.model_validate(merged.data)
    except ValidationError as exc:
        raise ConfigError(_problems(exc, merged)) from None

    ids = cfg.population.model_assignment.profile_ids()
    for extra in (cfg.memory.embedding_profile, cfg.subagents.utility_profile):
        if extra:
            ids.add(extra)
    profiles = _load_profiles(ids, root)
    try:
        cfg = TownConfig.model_validate(
            {**merged.data, "model_profiles": {k: p.model_dump(mode="json") for k, p in profiles.items()}}
        )
    except ValidationError as exc:
        raise ConfigError(_problems(exc, merged)) from None
    role_problems = _check_profile_roles(cfg)
    if role_problems:
        raise ConfigError(role_problems)

    sources = [layer.source for layer in layers if layer and (layer.data or not layer.source.startswith("<"))]
    sources += [str(root / "model_profiles" / f"{p}.yaml") for p in sorted(profiles)]
    return ResolvedTown(cfg, config_hash(cfg), sources, {**(overrides or {}), **(sets or {})})


# ---------------------------------------------------------------- experiments and societies
def load_experiment(path: Path | str) -> ExperimentConfig:
    layer = read_yaml(Path(path))
    merged = Merged()
    merged.add(layer)
    try:
        return ExperimentConfig.model_validate(layer.data)
    except ValidationError as exc:
        raise ConfigError(_problems(exc, merged)) from None


def load_observer(path: Path | str) -> ObserverConfig:
    layer = read_yaml(Path(path))
    merged = Merged()
    merged.add(layer)
    try:
        return ObserverConfig.model_validate(layer.data)
    except ValidationError as exc:
        raise ConfigError(_problems(exc, merged)) from None


def _split_overrides(
    overrides: Mapping[str, Any], town_ids: set[str]
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    common: dict[str, Any] = {}
    per_town: dict[str, dict[str, Any]] = {t: {} for t in town_ids}
    for key, value in overrides.items():
        if key.startswith("towns."):
            _, town_id, *rest = key.split(".")
            if town_id not in town_ids:
                raise ConfigError([f"override {key!r}: unknown town {town_id!r}"])
            if not rest:
                raise ConfigError([f"override {key!r}: missing key after town id"])
            per_town[town_id][".".join(rest)] = value
        else:
            common[key] = value
    return common, per_town


def resolve_condition(
    experiment_file: Path | str,
    condition_id: str,
    repeat: int = 0,
    *,
    root: Path | str = DEFAULT_ROOT,
    sets: Mapping[str, Any] | None = None,
    same_host: bool = False,
) -> dict[str, ResolvedTown]:
    """Resolve every town of one experiment condition and repeat."""
    root = Path(root)
    exp = load_experiment(experiment_file).experiment
    condition = next((c for c in exp.conditions if c.id == condition_id), None)
    if condition is None:
        raise ConfigError(
            [f"{experiment_file}: no condition {condition_id!r} (have {[c.id for c in exp.conditions]})"]
        )
    town_files = [root / t for t in exp.base.towns]
    raw_ids: dict[str, Path] = {}
    for tf in town_files:
        tid = _get(read_yaml(tf).data, "town.town_id")
        if not isinstance(tid, str):
            raise ConfigError([f"{tf}: town.town_id missing"])
        if tid in raw_ids:
            raise ConfigError([f"{tf}: duplicate town_id {tid!r} (also in {raw_ids[tid]})"])
        raw_ids[tid] = tf
    common, per_town = _split_overrides(condition.overrides, set(raw_ids))
    run_overrides: dict[str, Any] = {"simulation.seed": exp.seed_for(repeat)}
    if exp.max_ticks is not None:
        run_overrides["simulation.max_ticks"] = exp.max_ticks
    towns = {
        tid: load_town(
            tf,
            root=root,
            simulation_file=exp.base.simulation,
            overrides={**run_overrides, **common, **per_town[tid]},
            sets=sets,
            override_source=f"{Path(experiment_file).name}:{condition_id}",
        )
        for tid, tf in raw_ids.items()
    }
    check_society({t: r.config for t, r in towns.items()}, same_host=same_host)
    return towns


def expected_edges(topology: Any, town_ids: Iterable[str]) -> set[frozenset[str]]:
    ids = sorted(town_ids)
    if topology == "none" or len(ids) < 2:
        return set()
    if topology == "full_mesh":
        return {frozenset((a, b)) for i, a in enumerate(ids) for b in ids[i + 1 :]}
    if topology == "line":
        return {frozenset(p) for p in itertools.pairwise(ids)}
    if topology == "ring":
        edges = {frozenset(p) for p in itertools.pairwise(ids)}
        if len(ids) > 2:
            edges.add(frozenset((ids[-1], ids[0])))
        return edges
    if isinstance(topology, StarTopology):
        return {frozenset((topology.centre, t)) for t in ids if t != topology.centre}
    return {frozenset(e) for e in topology}


def check_society(towns: Mapping[str, TownConfig], *, same_host: bool = False) -> None:
    """Cross-town checks: topology agreement, peer symmetry, port clashes on one host."""
    problems: list[str] = []
    ids = set(towns)
    networked = {t: c.network for t, c in towns.items() if c.network is not None}
    topologies = {canonical_json(n.model_dump(mode="json")["topology"]) for n in networked.values()}
    if len(topologies) > 1:
        problems.append(f"towns disagree on network.topology: {sorted(topologies)}")
    elif networked:
        topology = next(iter(networked.values())).topology
        for edge in sorted(expected_edges(topology, ids), key=sorted):
            a, b = sorted(edge)
            for x, y in ((a, b), (b, a)):
                if x not in ids:
                    problems.append(f"topology refers to unknown town {x!r}")
                    continue
                net = towns[x].network
                if net is None:
                    problems.append(f"{x}: topology connects it to {y} but it has no network section")
                elif y not in {p.town_id for p in net.peers}:
                    problems.append(f"{x}: network.peers is missing {y} (topology connects them)")
    for t, net in networked.items():
        for peer in net.peers:
            if peer.town_id not in ids:
                problems.append(f"{t}: network.peers lists {peer.town_id}, which is not in this society")
            else:
                other = towns[peer.town_id].network
                if other is None or t not in {p.town_id for p in other.peers}:
                    problems.append(f"{t} lists {peer.town_id} as a peer but not the other way round")
    if same_host:
        seen: dict[str, str] = {}
        for t, c in sorted(towns.items()):
            claims = [f"port {c.town.api.port}", f"storage {c.town.storage.path}"]
            if c.network:
                claims.append(f"port {c.network.listen.port}")
            for claim in claims:
                if claim in seen:
                    problems.append(f"{t}: {claim} already used by {seen[claim]}")
                seen[claim] = t
    if problems:
        raise ConfigError(problems)
