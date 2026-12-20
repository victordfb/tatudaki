import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when

scenarios("architecture.feature")

CAVA_PROJECT_DIR = Path(__file__).resolve().parents[2]
BROKEN_CONTRACT = "Domain imports only the standard library and the shared kernel"
CONTRACTS_THAT_MUST_STAY_KEPT = [
    "Shared kernel imports only the standard library",
    "Application does not import infrastructure",
    "Core never imports entry modules or the composition root",
    "Entry modules import only commands, queries and the mediator port",
    "Bounded-context domains are independent",
]


@given("a module in cava.core.planning.domain imports sqlite3", target_fixture="project_copy")
def project_copy_with_layer_violation(tmp_path: Path) -> Path:
    shutil.copytree(CAVA_PROJECT_DIR / "src", tmp_path / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(CAVA_PROJECT_DIR / "pyproject.toml", tmp_path / "pyproject.toml")
    probe = tmp_path / "src" / "cava" / "core" / "planning" / "domain" / "layer_violation_probe.py"
    probe.write_text("import sqlite3\n", encoding="utf-8")
    return tmp_path


@when("CI runs", target_fixture="lint_imports_run")
def run_lint_imports(project_copy: Path) -> subprocess.CompletedProcess[str]:
    lint_imports = shutil.which("lint-imports", path=str(Path(sys.executable).parent))
    if lint_imports is None:
        pytest.fail("lint-imports is not installed next to the running interpreter")
    return subprocess.run(
        [lint_imports, "--no-cache"],
        cwd=project_copy,
        env={**os.environ, "PYTHONPATH": str(project_copy / "src")},
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


@then("import-linter fails naming the broken contract")
def import_linter_fails_naming_the_broken_contract(lint_imports_run: subprocess.CompletedProcess[str]) -> None:
    output = lint_imports_run.stdout + lint_imports_run.stderr
    assert lint_imports_run.returncode != 0, output
    assert f"{BROKEN_CONTRACT} BROKEN" in output
    assert "cava.core.planning.domain.layer_violation_probe -> sqlite3" in output
    for contract in CONTRACTS_THAT_MUST_STAY_KEPT:
        assert f"{contract} KEPT" in output
