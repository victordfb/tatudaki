"""What the PyInstaller spec bundles, computed from the source tree. Pure Python: it imports nothing of PyInstaller."""

from pathlib import Path

HIDDEN_IMPORTS: tuple[str, ...] = ("sqlalchemy.dialects.sqlite",)

EXCLUDES: tuple[str, ...] = (
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "pytest",
    "pytest_bdd",
    "mypy",
    "ruff",
)

ALEMBIC_ENVIRONMENT_FILES: tuple[str, ...] = ("env.py", "script.py.mako")


def migration_data(src_root: Path) -> tuple[tuple[str, str], ...]:
    """`(source file, destination folder)` for every revision file and the Alembic environment.

    Alembic loads revisions by path, so they must exist on disk in the bundle at the same relative folders. A new
    bounded context is picked up by its `infrastructure/persistence/migrations` folder, without editing the spec.
    """
    entries: list[tuple[str, str]] = []
    for folder in sorted((src_root / "cava" / "core").glob("*/infrastructure/persistence/migrations")):
        destination = folder.relative_to(src_root).as_posix()
        entries.extend((str(file), destination) for file in sorted(folder.glob("*.py")))
    environment = src_root / "cava" / "app" / "migrations"
    destination = environment.relative_to(src_root).as_posix()
    entries.extend((str(environment / name), destination) for name in ALEMBIC_ENVIRONMENT_FILES)
    return tuple(entries)
