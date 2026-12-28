# PyInstaller spec of the Windows build: one folder `dist/Cava` holding Cava.exe. Run it from `cava/`:
#   uv run pyinstaller packaging/cava.spec --noconfirm --distpath dist --workpath build/pyinstaller
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

PACKAGING = Path(SPECPATH)
PROJECT = PACKAGING.parent
sys.path.insert(0, str(PACKAGING))

import bundle_manifest  # noqa: E402

BRAND_ICON = PACKAGING / "brand" / "cava.ico"
ICON = BRAND_ICON if BRAND_ICON.is_file() else PACKAGING / "cava.ico"

datas = [(source, destination) for source, destination in bundle_manifest.migration_data(PROJECT / "src")]
datas += collect_data_files("playwright")
datas += collect_data_files("tzdata")
highs_datas, highs_binaries, highs_hidden = collect_all("highspy")
datas += highs_datas
hiddenimports = list(bundle_manifest.HIDDEN_IMPORTS) + collect_submodules("alembic") + highs_hidden

a = Analysis(
    [str(PACKAGING / "launcher.py")],
    pathex=[str(PROJECT / "src")],
    binaries=highs_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=list(bundle_manifest.EXCLUDES),
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Cava",
    console=False,
    icon=str(ICON),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Cava", upx=False)
