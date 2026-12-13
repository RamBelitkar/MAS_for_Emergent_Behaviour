"""``python -m mas.config check|resolve|diff``

check   FILE...                    validate town / experiment / observer files; print hashes
resolve FILE [--condition C] [--repeat N] [--town T]
                                   print the fully resolved (redacted) configuration
diff    A B                        differences between two resolved configs; A/B are
                                   ``town.yaml`` or ``experiment.yaml:condition[:town]``
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

from mas.config.loader import (
    DEFAULT_ROOT,
    ConfigError,
    ResolvedTown,
    diff,
    load_experiment,
    load_observer,
    load_town,
    parse_set,
    read_yaml,
    resolve_condition,
)


def _kind(path: Path) -> str:
    keys = set(read_yaml(path).data)
    if "experiment" in keys:
        return "experiment"
    if "observer" in keys or "emergence" in keys:
        return "observer"
    if "model_profile" in keys:
        return "model_profile"
    return "town"


def _resolve_one(spec: str, root: Path, sets: dict[str, Any], repeat: int, same_host: bool) -> ResolvedTown:
    file_part, _, rest = spec.partition(".yaml:")
    if rest:
        path = Path(file_part + ".yaml")
        condition, _, town = rest.partition(":")
        towns = resolve_condition(path, condition, repeat, root=root, sets=sets, same_host=same_host)
        if not town:
            if len(towns) != 1:
                raise ConfigError([f"{spec}: several towns {sorted(towns)}; add ':<town_id>'"])
            return next(iter(towns.values()))
        if town not in towns:
            raise ConfigError([f"{spec}: no town {town!r} (have {sorted(towns)})"])
        return towns[town]
    return load_town(Path(spec), root=root, sets=sets)


def cmd_check(args: argparse.Namespace) -> int:
    ok = True
    sets = parse_set(args.set)
    for f in args.files:
        path = Path(f)
        try:
            kind = _kind(path)
            if kind == "experiment":
                exp = load_experiment(path).experiment
                for cond in exp.conditions:
                    towns = resolve_condition(
                        path, cond.id, 0, root=args.root, sets=sets, same_host=args.same_host
                    )
                    for tid, r in sorted(towns.items()):
                        print(f"OK  {path} [{cond.id}] {tid}  {r.hash}")
            elif kind == "observer":
                load_observer(path)
                print(f"OK  {path} (observer)")
            elif kind == "model_profile":
                print(f"--  {path}: model profiles are checked when a town references them")
            else:
                r = load_town(path, root=args.root, sets=sets)
                print(f"OK  {path} {r.config.town.town_id}  {r.hash}")
        except ConfigError as exc:
            ok = False
            print(f"ERR {path}", file=sys.stderr)
            for p in exc.problems:
                print(f"    {p}", file=sys.stderr)
    return 0 if ok else 1


def cmd_resolve(args: argparse.Namespace) -> int:
    sets = parse_set(args.set)
    try:
        path = Path(args.file)
        if _kind(path) == "experiment":
            if not args.condition:
                raise ConfigError(["experiment file: --condition is required"])
            towns = resolve_condition(path, args.condition, args.repeat, root=args.root, sets=sets)
            selected = {args.town: towns[args.town]} if args.town else towns
        else:
            r = load_town(path, root=args.root, sets=sets)
            selected = {r.config.town.town_id: r}
    except (ConfigError, KeyError) as exc:
        print(exc, file=sys.stderr)
        return 1
    for tid, r in sorted(selected.items()):
        print(f"# town {tid}  {r.hash}")
        print(f"# sources: {', '.join(r.sources)}")
        if args.json:
            print(json.dumps(r.dump(), indent=2, sort_keys=True))
        else:
            print(yaml.safe_dump(r.dump(), sort_keys=True, default_flow_style=False), end="")
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    sets = parse_set(args.set)
    try:
        a = _resolve_one(args.a, args.root, sets, args.repeat, False)
        b = _resolve_one(args.b, args.root, sets, args.repeat, False)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    changes = diff(a.dump(), b.dump())
    for key, old, new in changes:
        print(f"{key}: {json.dumps(old)} -> {json.dumps(new)}")
    if not changes:
        print("identical")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m mas.config")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="configs directory")
    parser.add_argument(
        "--set", action="append", default=[], metavar="KEY=VALUE", help="development override"
    )
    parser.add_argument("--repeat", type=int, default=0)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check")
    p_check.add_argument("files", nargs="+")
    p_check.add_argument("--same-host", action="store_true", help="also check port/storage clashes")
    p_check.set_defaults(fn=cmd_check)

    p_res = sub.add_parser("resolve")
    p_res.add_argument("file")
    p_res.add_argument("--condition")
    p_res.add_argument("--town")
    p_res.add_argument("--json", action="store_true")
    p_res.set_defaults(fn=cmd_resolve)

    p_diff = sub.add_parser("diff")
    p_diff.add_argument("a")
    p_diff.add_argument("b")
    p_diff.set_defaults(fn=cmd_diff)

    args = parser.parse_args(argv)
    result: int = args.fn(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
