from __future__ import annotations

import json

from mas.contracts.__main__ import main
from mas.contracts.events import EVENT_TYPES
from mas.contracts.registry import CONTRACTS


def test_export_writes_one_schema_per_contract(tmp_path):
    assert main(["export-schema", "--out", str(tmp_path)]) == 0
    files = {p.name for p in tmp_path.glob("*.schema.json")}
    assert len(files) == len(CONTRACTS) + len(EVENT_TYPES)
    obs = json.loads((tmp_path / "ObservationPacket.schema.json").read_text())
    assert "self" in obs["properties"]  # aliases are used, as the UI sees them
