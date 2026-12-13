# PyInstaller spec for mas-node (README_INSTALLATION §7). Build from the repo root:
#   pyinstaller --noconfirm --distpath build/package packaging/mas-node.spec
# Output: build/package/mas-node/ (one folder: the program + its libraries). The desktop app
# packs that folder as a resource; nothing else on the lab PCs needs Python.
# ruff: noqa
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "prototype"))

SKIP = ("mas.experiments", "mas.datasets", "observer.export", "observer.train")
hidden = [m for m in collect_submodules("mas") + collect_submodules("observer") if not m.startswith(SKIP)]
hidden += collect_submodules("uvicorn") + collect_submodules("websockets") + ["nacl.bindings", "_cffi_backend"]

a = Analysis(
    [str(ROOT / "packaging" / "mas_node.py")],
    pathex=[str(ROOT), str(ROOT / "prototype")],
    hiddenimports=hidden,
    # the observer dashboard is served by the observer service from <bundle>/frontend/dist
    datas=[(str(ROOT / "prototype" / "frontend" / "dist"), "frontend/dist")] + copy_metadata("mas"),
    excludes=["pyarrow", "scipy", "pytest", "hypothesis", "tkinter", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="mas-node", console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="mas-node", upx=False)
