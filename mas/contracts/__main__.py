"""``python -m mas.contracts export-schema [--out DIR]``

Writes one JSON Schema file per contract (and per event payload) for TypeScript type
generation in the desktop app (README_ELECTRON_APP §9).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mas.contracts.registry import CONTRACTS, event_payload_contracts


def export_schema(out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, model in sorted({**CONTRACTS, **event_payload_contracts()}.items()):
        schema = model.model_json_schema(by_alias=True)
        path = out / f"{name}.schema.json"
        path.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m mas.contracts")
    sub = parser.add_subparsers(dest="cmd", required=True)
    exp = sub.add_parser("export-schema", help="write JSON Schema files")
    exp.add_argument("--out", type=Path, default=Path("build/json-schema"))
    args = parser.parse_args(argv)
    if args.cmd == "export-schema":
        files = export_schema(args.out)
        print(f"wrote {len(files)} schema files to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
