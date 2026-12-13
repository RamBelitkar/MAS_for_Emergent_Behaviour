"""Lab setup (``python -m mas.lab``) and the connectivity view of the local API."""

from __future__ import annotations

import shutil
import stat
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from mas.config.loader import load_town
from mas.contracts.api import ObserverLinkView
from mas.contracts.net import LinkStatus
from mas.lab import doctor
from mas.lab.setup import LabError, init, install, load_lab, pack, role_info, whoami
from mas.lab.start import town_command
from mas.net.signing import Signer
from mas.town.views import connectivity
from tests.helpers import REPO

TOWNS = [("town-a", "10.0.0.11"), ("town-b", "10.0.0.12:9000"), ("town-c", "10.0.0.13")]


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "coord"
    shutil.copytree(REPO / "configs", repo / "configs")
    (repo / "prototype").mkdir()
    shutil.copytree(REPO / "prototype" / "configs", repo / "prototype" / "configs")
    return repo


def test_init_writes_configs_that_resolve_and_bundles_with_private_keys(tmp_path):
    repo = _repo(tmp_path)
    bundles = init(repo, towns=TOWNS, observer="10.0.0.10", run_id="society-run-100-lab", code_commit="abc")
    assert sorted(b.name for b in bundles) == ["observer", "town-a", "town-b", "town-c"]
    lab = load_lab(repo)
    assert lab.town("town-b").port == 9000 and lab.town("town-a").port == 8201
    assert lab.observer is not None and lab.observer.port == 8301

    resolved = load_town(repo / "configs/lab/town-a.yaml", root=repo / "configs")
    net = resolved.config.network
    assert net is not None
    assert (net.listen.host, net.listen.port) == ("0.0.0.0", 8201)
    assert {p.town_id: p.url for p in net.peers} == {
        "town-b": "ws://10.0.0.12:9000",
        "town-c": "ws://10.0.0.13:8201",
    }
    assert all(p.public_key == lab.town(p.town_id).public_key for p in net.peers)
    assert net.observer is not None and net.observer.url == "ws://10.0.0.10:8301"
    assert resolved.config.distributed.start_gate_s == 600
    assert resolved.config.town.storage.path == "data/lab/town-a.sqlite"

    obs = yaml.safe_load((repo / "prototype/configs/lab-observer.yaml").read_text())
    assert obs["listen"]["host"] == "0.0.0.0"
    assert {t["town_id"]: t["public_key"] for t in obs["towns"]} == {
        t.town_id: t.public_key for t in lab.towns
    }

    # a bundle holds only its own private key, readable by the owner only
    b = repo / "keys/lab-bundles/town-a"
    assert sorted(p.name for p in (b / "keys").iterdir()) == ["town-a.ed25519", "town-a.pub"]
    assert stat.S_IMODE((b / "keys/town-a.ed25519").stat().st_mode) == 0o600
    # the generated configs carry public keys only
    for f in (repo / "configs/lab").iterdir():
        assert "PRIVATE" not in f.read_text().upper()


def test_install_on_another_pc_and_role_detection(tmp_path):
    repo = _repo(tmp_path)
    init(repo, towns=TOWNS, observer="10.0.0.10", run_id="society-run-100-lab")
    pc = tmp_path / "pc-b"
    shutil.copytree(REPO / "configs", pc / "configs")
    installed = install(pc, repo / "keys/lab-bundles/town-b")
    assert "keys/town-b.ed25519" in installed and "configs/lab/town-b.yaml" in installed
    lab = load_lab(pc)
    assert whoami(pc, lab) == "town-b"
    with pytest.raises(LabError, match="not in the lab file"):
        whoami(pc, lab, "town-x")
    # the coordinator holds every key: it must say which role it plays
    with pytest.raises(LabError, match="--as"):
        whoami(repo, lab)
    # a different existing key is never replaced silently
    Signer.generate().save(tmp_path / "pc-c" / "keys" / "town-c.ed25519")
    shutil.copytree(REPO / "configs", tmp_path / "pc-c" / "configs")
    with pytest.raises(LabError, match="different key"):
        install(tmp_path / "pc-c", repo / "keys/lab-bundles/town-c")


def test_doctor_flags_a_wrong_key_and_tolerates_absent_peers(tmp_path):
    repo = _repo(tmp_path)
    init(
        repo,
        towns=[("town-a", "127.0.0.1:1"), ("town-b", "127.0.0.1:2")],
        observer=None,
        run_id="society-run-100-lab",
    )
    lab = load_lab(repo)
    checks = {c.name: c for c in doctor.run(repo, lab, "town-a")}
    assert checks["identity key"].level == "OK"
    assert checks["config"].level == "OK"
    assert checks["peer town-b"].level == "WARN"  # not started yet: not a failure
    assert not doctor.failed(list(checks.values()))
    Signer.generate().save(repo / "keys/town-a.ed25519")
    checks = {c.name: c for c in doctor.run(repo, lab, "town-a")}
    assert checks["identity key"].level == "FAIL"


def test_town_command_resumes_when_the_database_exists(tmp_path):
    repo = _repo(tmp_path)
    init(repo, towns=TOWNS[:2], observer=None, run_id="society-run-100-lab")
    lab = load_lab(repo)
    first = town_command(repo, lab, "town-a", "python")
    assert "--run-id" in first and "--resume" not in first and "--network" in first
    (repo / "data/lab").mkdir(parents=True)
    (repo / "data/lab/town-a.sqlite").write_bytes(b"")
    assert "--resume" in town_command(repo, lab, "town-a", "python")


def _rt(links: dict[str, LinkStatus], *, waiting: str | None = None, behind: bool = False) -> SimpleNamespace:
    net = SimpleNamespace(status=lambda: links) if links else None
    return SimpleNamespace(net=net, tick=120, waiting=waiting, behind_peers=lambda: behind)


def _link(t: str, state: str, down: int | None = None, outbox: int = 0) -> LinkStatus:
    return LinkStatus(town_id=t, state=state, outbox=outbox, down_since_tick=down)  # type: ignore[arg-type]


def test_connectivity_modes():
    assert connectivity(_rt({}), None).mode == "standalone"  # type: ignore[arg-type]
    up = {"town-b": _link("town-b", "connected"), "town-c": _link("town-c", "connected")}
    obs_up = ObserverLinkView(state="connected", delivered_seq=10)
    c = connectivity(_rt(up, behind=True), obs_up)  # type: ignore[arg-type]
    assert c.mode == "online" and c.catching_up and c.offline_since_tick is None
    part = {"town-b": _link("town-b", "connected"), "town-c": _link("town-c", "disconnected", 90, outbox=7)}
    c = connectivity(_rt(part), obs_up)  # type: ignore[arg-type]
    assert c.mode == "partial" and c.peers["town-c"].pending == 7 and c.peers["town-c"].down_since_tick == 90
    down = {"town-b": _link("town-b", "disconnected", 80), "town-c": _link("town-c", "disconnected", 95)}
    obs_down = ObserverLinkView(state="disconnected", behind=300, down_since_tick=70)
    c = connectivity(_rt(down, waiting="round_barrier"), obs_down)  # type: ignore[arg-type]
    assert c.mode == "offline" and c.offline_since_tick == 95 and c.waiting == "round_barrier"
    assert c.observer is not None and c.observer.behind == 300


def test_setup_files_install_a_pc_and_a_new_lab_moves_the_old_run_aside(tmp_path):
    """The packaged app's path: one ``.maslab`` file per PC (README_INSTALLATION)."""
    coord = _repo(tmp_path)
    bundles = init(coord, towns=TOWNS, observer="10.0.0.10", run_id="society-run-100-lab")
    files = {b.name: pack(b, tmp_path / "usb") for b in bundles}
    assert sorted(f.name for f in files.values()) == [
        "observer.maslab",
        "town-a.maslab",
        "town-b.maslab",
        "town-c.maslab",
    ]
    assert stat.S_IMODE(files["town-b"].stat().st_mode) == 0o600

    pc = tmp_path / "town-b-pc"
    shutil.copytree(REPO / "configs", pc / "configs")
    install(pc, files["town-b"])
    lab = load_lab(pc)
    assert whoami(pc, lab) == "town-b"
    assert not (pc / "keys" / "town-a.ed25519").exists()
    info = role_info(lab, "town-b")
    assert info["role"] == "town" and info["config"] == "configs/lab/town-b.yaml"
    assert info["db"] == "data/lab/town-b.sqlite" and info["run_id"] == "society-run-100-lab"
    assert role_info(lab, "observer")["config"] == "configs/lab-observer.yaml"

    # the same file again keeps the run; a new lab moves its databases aside and starts fresh
    (pc / "data" / "lab").mkdir(parents=True)
    (pc / "data" / "lab" / "town-b.sqlite").write_text("old run")
    install(pc, files["town-b"])
    assert (pc / "data" / "lab" / "town-b.sqlite").exists()
    bundles = init(coord, towns=TOWNS, observer="10.0.0.10", run_id="society-run-101-lab")
    new = pack(next(b for b in bundles if b.name == "town-b"), tmp_path / "usb2")
    install(pc, new)
    assert not (pc / "data" / "lab").exists()
    assert [p.name.startswith("lab-before-") for p in (pc / "data").iterdir()] == [True]
    assert load_lab(pc).run_id == "society-run-101-lab"


def test_setup_file_must_be_a_safe_zip(tmp_path):
    bad = tmp_path / "evil.maslab"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../outside.txt", "x")
    with pytest.raises(LabError, match="unsafe path"):
        install(tmp_path / "pc", bad)
    junk = tmp_path / "junk.maslab"
    junk.write_text("not a zip")
    with pytest.raises(LabError, match="not a setup file"):
        install(tmp_path / "pc", junk)
    assert not (tmp_path / "outside.txt").exists()
