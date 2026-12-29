import ast
from pathlib import Path, PurePosixPath

import pytest

from cava.app.database import MIGRATION_VERSION_LOCATIONS
from tests.unit.packaging.packaging_support import PACKAGING, SRC, bundle_manifest, read


def destinations(entries: tuple[tuple[str, str], ...]) -> set[str]:
    return {destination for _source, destination in entries}


def a_source_tree(root: Path, contexts: tuple[str, ...]) -> Path:
    src = root / "src"
    for context in contexts:
        folder = src / "cava" / "core" / context / "infrastructure" / "persistence" / "migrations"
        folder.mkdir(parents=True)
        (folder / "__init__.py").write_text("", encoding="utf-8")
        (folder / f"{context}_0001_first.py").write_text("revision = 'x'", encoding="utf-8")
        (folder / f"{context}_0002_second.py").write_text("revision = 'y'", encoding="utf-8")
        (folder / "notes.txt").write_text("not a revision", encoding="utf-8")
    environment = src / "cava" / "app" / "migrations"
    environment.mkdir(parents=True)
    for name in ("env.py", "script.py.mako", "other.txt"):
        (environment / name).write_text("x", encoding="utf-8")
    return src


def test_every_migration_folder_of_the_application_is_in_the_manifest() -> None:
    entries = bundle_manifest().migration_data(SRC)

    wanted = {
        PurePosixPath(Path(location).relative_to(SRC).as_posix()).as_posix() for location in MIGRATION_VERSION_LOCATIONS
    }
    assert wanted <= destinations(entries)


def test_every_destination_is_a_relative_posix_folder_that_exists_in_the_source_tree() -> None:
    for _source, destination in bundle_manifest().migration_data(SRC):
        assert "\\" not in destination
        assert not PurePosixPath(destination).is_absolute()
        assert (SRC / destination).is_dir()


def test_every_revision_file_of_every_folder_is_listed_with_its_folder() -> None:
    entries = bundle_manifest().migration_data(SRC)

    for location in MIGRATION_VERSION_LOCATIONS:
        folder = Path(location)
        expected = {str(file) for file in folder.glob("*.py")}
        listed = {source for source, destination in entries if destination == folder.relative_to(SRC).as_posix()}
        assert expected
        assert expected == listed


def test_the_alembic_environment_files_travel_to_app_migrations() -> None:
    entries = bundle_manifest().migration_data(SRC)

    environment = {Path(source).name for source, destination in entries if destination == "cava/app/migrations"}
    assert environment == {"env.py", "script.py.mako"}


def test_the_entries_are_tuples_of_a_source_path_and_a_destination() -> None:
    entries = bundle_manifest().migration_data(SRC)

    assert isinstance(entries, tuple)
    for entry in entries:
        assert isinstance(entry, tuple)
        assert len(entry) == 2
        assert Path(entry[0]).is_file()


def test_the_manifest_is_deterministic() -> None:
    module = bundle_manifest()

    assert module.migration_data(SRC) == module.migration_data(SRC)


def test_a_ninth_context_folder_is_picked_up_without_touching_the_spec(tmp_path: Path) -> None:
    src = a_source_tree(tmp_path, ("alpha", "beta", "gamma"))
    before = bundle_manifest().migration_data(src)
    extra = src / "cava" / "core" / "ninth" / "infrastructure" / "persistence" / "migrations"
    extra.mkdir(parents=True)
    (extra / "ninth_0001_create.py").write_text("revision = 'n'", encoding="utf-8")

    after = bundle_manifest().migration_data(src)

    assert "cava/core/ninth/infrastructure/persistence/migrations" in destinations(after)
    assert len(after) == len(before) + 1


def test_non_python_files_in_a_folder_are_not_bundled_as_revisions(tmp_path: Path) -> None:
    src = a_source_tree(tmp_path, ("alpha",))

    names = {Path(source).name for source, _destination in bundle_manifest().migration_data(src)}

    assert "notes.txt" not in names
    assert "other.txt" not in names
    assert {"alpha_0001_first.py", "alpha_0002_second.py", "env.py", "script.py.mako"} <= names


def test_the_destination_does_not_depend_on_the_operating_system_separator(tmp_path: Path) -> None:
    src = a_source_tree(tmp_path / "pasta com espaços e João", ("alpha",))

    for _source, destination in bundle_manifest().migration_data(src):
        assert "\\" not in destination


def test_the_manifest_imports_nothing_of_pyinstaller() -> None:
    tree = ast.parse(read(PACKAGING / "bundle_manifest.py"))
    imported = {
        alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names
    } | {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}

    assert "PyInstaller" not in imported


def test_the_hidden_imports_name_the_sqlite_dialect() -> None:
    assert "sqlalchemy.dialects.sqlite" in bundle_manifest().HIDDEN_IMPORTS


def test_the_excludes_name_unused_qt_modules_and_test_only_libraries() -> None:
    excludes = set(bundle_manifest().EXCLUDES)

    assert {"PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtMultimedia"} <= excludes
    assert {"PySide6.QtPdf", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.Qt3DCore"} <= excludes
    assert {"pytest", "pytest_bdd", "mypy", "ruff"} <= excludes


def test_the_excludes_keep_every_qt_module_the_app_imports() -> None:
    imported: set[str] = set()
    for path in (SRC / "cava" / "desktop" / "qt").glob("*.py"):
        for node in ast.walk(ast.parse(read(path))):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("PySide6"):
                imported.add(node.module)
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names if alias.name.startswith("PySide6"))
    for path in (PACKAGING).glob("*.py"):
        for node in ast.walk(ast.parse(read(path))):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("PySide6"):
                imported.add(node.module)

    excludes = set(bundle_manifest().EXCLUDES)

    assert {"PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets"} <= imported
    for module in imported:
        assert module not in excludes, module
        assert not any(module.startswith(f"{excluded}.") for excluded in excludes), module


@pytest.mark.parametrize("module", ["PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6"])
def test_the_core_qt_modules_are_never_excluded(module: str) -> None:
    assert module not in bundle_manifest().EXCLUDES
