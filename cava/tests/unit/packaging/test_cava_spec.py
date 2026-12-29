import ast
import re
import shutil
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from cava.app.database import MIGRATION_VERSION_LOCATIONS
from tests.unit.packaging.packaging_support import PACKAGING, SRC, read

SPEC = PACKAGING / "cava.spec"


class Recorder:
    """Stands in for the PyInstaller classes the spec calls; it keeps the keyword arguments."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.args = args
        self.kwargs = kwargs
        self.pure = ["pure"]
        self.scripts = ["scripts"]
        self.binaries = ["binaries"]
        self.datas = ["datas"]


class Hooks:
    def __init__(self) -> None:
        self.data_files: list[str] = []
        self.all: list[str] = []
        self.submodules: list[str] = []

    def collect_data_files(self, name: str) -> list[tuple[str, str]]:
        self.data_files.append(name)
        return [(f"{name}-file", f"{name}-folder")]

    def collect_all(self, name: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[str]]:
        self.all.append(name)
        return [(f"{name}-data", "x")], [(f"{name}-binary", ".")], [f"{name}.hidden"]

    def collect_submodules(self, name: str) -> list[str]:
        self.submodules.append(name)
        return [f"{name}.sub"]


def run_spec(monkeypatch: pytest.MonkeyPatch, packaging: Path) -> tuple[dict[str, Any], Hooks]:
    """Executes the spec with fakes for PyInstaller; the real build runs only in CI."""
    hooks = Hooks()
    utils = types.ModuleType("PyInstaller.utils")
    hooks_module = types.ModuleType("PyInstaller.utils.hooks")
    for name in ("collect_all", "collect_data_files", "collect_submodules"):
        setattr(hooks_module, name, getattr(hooks, name))
    package = types.ModuleType("PyInstaller")
    monkeypatch.setitem(sys.modules, "PyInstaller", package)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils", utils)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks_module)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delitem(sys.modules, "bundle_manifest", raising=False)
    namespace: dict[str, Any] = {
        "SPECPATH": str(packaging),
        "Analysis": Recorder,
        "PYZ": Recorder,
        "EXE": Recorder,
        "COLLECT": Recorder,
        "__name__": "cava_spec_under_test",
    }
    exec(compile(read(packaging / "cava.spec"), str(packaging / "cava.spec"), "exec"), namespace)
    monkeypatch.delitem(sys.modules, "bundle_manifest", raising=False)
    return namespace, hooks


def a_project(tmp_path: Path, brand_icon: bool = False) -> Path:
    project = tmp_path / "pasta com espaços" / "cava"
    packaging = project / "packaging"
    packaging.mkdir(parents=True)
    for name in ("cava.spec", "bundle_manifest.py", "launcher.py"):
        shutil.copy(PACKAGING / name, packaging / name)
    folder = project / "src" / "cava" / "core" / "alpha" / "infrastructure" / "persistence" / "migrations"
    folder.mkdir(parents=True)
    (folder / "alpha_0001_first.py").write_text("x", encoding="utf-8")
    environment = project / "src" / "cava" / "app" / "migrations"
    environment.mkdir(parents=True)
    (environment / "env.py").write_text("x", encoding="utf-8")
    (environment / "script.py.mako").write_text("x", encoding="utf-8")
    if brand_icon:
        (packaging / "brand").mkdir()
        (packaging / "brand" / "cava.ico").write_bytes(b"\x00\x00\x01\x00")
    return packaging


def test_the_spec_is_valid_python() -> None:
    compile(read(SPEC), str(SPEC), "exec")
    ast.parse(read(SPEC))


def test_the_spec_names_the_app_the_console_mode_the_icon_the_manifest_and_collect() -> None:
    text = read(SPEC)

    assert 'name="Cava"' in text
    assert "console=False" in text
    assert "icon=" in text
    assert "cava.ico" in text
    assert "bundle_manifest" in text
    assert "COLLECT(" in text
    assert "upx=False" in text


def test_running_the_spec_builds_one_folder_called_cava_without_a_console(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    namespace, _hooks = run_spec(monkeypatch, a_project(tmp_path))

    exe, collect = namespace["exe"], namespace["coll"]
    assert exe.kwargs["name"] == "Cava"
    assert exe.kwargs["console"] is False
    assert exe.kwargs["upx"] is False
    assert exe.kwargs["exclude_binaries"] is True
    assert collect.kwargs["name"] == "Cava"
    assert collect.kwargs["upx"] is False


def test_the_entry_script_is_the_launcher(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    namespace, _hooks = run_spec(monkeypatch, a_project(tmp_path))

    scripts = namespace["a"].args[0]
    assert [Path(script).name for script in scripts] == ["launcher.py"]
    assert Path(namespace["a"].kwargs["pathex"][0]).name == "src"


def test_the_datas_hold_the_migration_folders_of_the_manifest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    packaging = a_project(tmp_path)

    namespace, _hooks = run_spec(monkeypatch, packaging)

    datas = namespace["a"].kwargs["datas"]
    destinations = {destination for _source, destination in datas}
    assert "cava/core/alpha/infrastructure/persistence/migrations" in destinations
    assert "cava/app/migrations" in destinations
    assert {Path(source).name for source, destination in datas if destination == "cava/app/migrations"} == {
        "env.py",
        "script.py.mako",
    }


def test_on_the_real_tree_the_spec_bundles_every_migration_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    namespace, _hooks = run_spec(monkeypatch, PACKAGING)

    destinations = {destination for _source, destination in namespace["a"].kwargs["datas"]}
    for location in MIGRATION_VERSION_LOCATIONS:
        assert Path(location).relative_to(SRC).as_posix() in destinations


def test_the_spec_collects_playwright_tzdata_highspy_and_the_alembic_submodules(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    namespace, hooks = run_spec(monkeypatch, a_project(tmp_path))

    assert hooks.data_files == ["playwright", "tzdata"]
    assert hooks.all == ["highspy"]
    assert hooks.submodules == ["alembic"]
    analysis = namespace["a"].kwargs
    assert ("playwright-file", "playwright-folder") in analysis["datas"]
    assert ("tzdata-file", "tzdata-folder") in analysis["datas"]
    assert ("highspy-data", "x") in analysis["datas"]
    assert ("highspy-binary", ".") in analysis["binaries"]


def test_the_hidden_imports_hold_the_sqlite_dialect_alembic_and_highspy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    namespace, _hooks = run_spec(monkeypatch, a_project(tmp_path))

    hidden = namespace["a"].kwargs["hiddenimports"]
    assert "sqlalchemy.dialects.sqlite" in hidden
    assert "alembic.sub" in hidden
    assert "highspy.hidden" in hidden


def test_the_excludes_are_the_manifests_and_never_hide_qt_core_gui_widgets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    namespace, _hooks = run_spec(monkeypatch, a_project(tmp_path))

    excludes = namespace["a"].kwargs["excludes"]
    assert "PySide6.QtWebEngineCore" in excludes
    assert "pytest" in excludes
    assert not {"PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets"} & set(excludes)


def test_without_a_brand_icon_the_generated_one_is_used(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    packaging = a_project(tmp_path)

    namespace, _hooks = run_spec(monkeypatch, packaging)

    assert Path(namespace["exe"].kwargs["icon"]) == packaging / "cava.ico"


def test_a_brand_icon_takes_precedence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    packaging = a_project(tmp_path, brand_icon=True)

    namespace, _hooks = run_spec(monkeypatch, packaging)

    assert Path(namespace["exe"].kwargs["icon"]) == packaging / "brand" / "cava.ico"


def test_the_qt_platform_plugins_are_left_to_the_pyinstaller_hooks() -> None:
    text = read(SPEC)

    assert "QtCore" not in text
    assert "excludes=list(bundle_manifest.EXCLUDES)" in text


def test_the_packaging_files_hold_no_secret() -> None:
    suspicious = re.compile(r"(password|passwd|secret|api[_-]?key|token|credential)\s*[=:]", re.IGNORECASE)
    for name in ("cava.spec", "cava.iss", "launcher.py", "make_icon.py", "bundle_manifest.py", "README.md"):
        assert suspicious.search(read(PACKAGING / name)) is None, name
