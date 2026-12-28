import re
import tomllib

from tests.unit.packaging.packaging_support import CAVA, PACKAGING, REPOSITORY, read


def pyproject() -> dict[str, object]:
    return tomllib.loads(read(CAVA / "pyproject.toml"))


def names(requirements: list[str]) -> set[str]:
    return {
        requirement.split(">")[0].split("=")[0].split("<")[0].split("[")[0].strip().lower()
        for requirement in requirements
    }


def test_pyinstaller_is_not_a_runtime_dependency() -> None:
    project = pyproject()["project"]
    assert isinstance(project, dict)

    assert "pyinstaller" not in names(project["dependencies"])


def test_pyinstaller_is_in_the_build_group() -> None:
    groups = pyproject()["dependency-groups"]
    assert isinstance(groups, dict)

    assert "pyinstaller" in names(groups["build"])
    assert any(requirement.startswith("pyinstaller>=") for requirement in groups["build"])


def test_pyinstaller_is_not_in_the_dev_group_so_the_verify_job_never_installs_it() -> None:
    groups = pyproject()["dependency-groups"]
    assert isinstance(groups, dict)

    assert "pyinstaller" not in names(groups["dev"])


def test_the_lock_resolved_pyinstaller() -> None:
    assert 'name = "pyinstaller"' in read(CAVA / "uv.lock")


def test_the_ci_verify_job_syncs_only_the_dev_group() -> None:
    ci = read(REPOSITORY / ".github" / "workflows" / "cava-ci.yml")

    assert "--group build" not in ci


def test_the_application_never_imports_pyinstaller() -> None:
    src = CAVA / "src"
    offenders = [
        path.relative_to(src).as_posix()
        for path in src.rglob("*.py")
        if re.search(r"^\s*(import|from)\s+PyInstaller\b", read(path), re.MULTILINE)
    ]

    assert offenders == []


def test_the_launcher_calls_the_real_entry_point() -> None:
    text = read(PACKAGING / "launcher.py")

    assert "from cava.app.desktop_launch import application" in text
    assert "raise SystemExit(application())" in text


def test_the_gitignore_lists_the_generated_icon_and_the_build_folders() -> None:
    text = read(REPOSITORY / ".gitignore")

    assert "cava/packaging/cava.ico" in text
    assert "cava/dist/" in text
    assert "cava/build/" in text


def test_the_manual_checklist_has_all_fifteen_steps() -> None:
    text = read(PACKAGING / "README.md")
    checklist = text[text.index("Manual checklist") :]

    for number in range(1, 16):
        assert f"\n{number}. " in checklist


def test_the_docs_record_q66_and_the_packaging_row() -> None:
    product = read(REPOSITORY / "docs" / "product.md")
    architecture = read(REPOSITORY / "docs" / "cava-architecture-and-mvp.md")

    assert "**Q66**" in product
    assert "Cava Windows packaging (M3-9)" in product
    assert "Inno Setup" in architecture
    assert "browsers" in architecture


def test_the_agents_table_mentions_the_ci_only_package_command() -> None:
    agents = read(REPOSITORY / "AGENTS.md")

    assert "cava-package.yml" in agents
    assert "--group build" in agents
