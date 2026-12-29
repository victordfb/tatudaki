import re

from tests.unit.packaging.packaging_support import CAVA, REPOSITORY, WORKFLOW, read

TEXT = read(WORKFLOW)


def position(fragment: str) -> int:
    index = TEXT.find(fragment)
    assert index >= 0, fragment
    return index


def test_the_job_runs_on_windows() -> None:
    assert re.search(r"^\s+runs-on: windows-latest\s*$", TEXT, re.MULTILINE)


def test_the_triggers_are_manual_dispatch_with_a_version_and_cava_tags_only() -> None:
    on_block = TEXT[position("\non:") : position("\npermissions:")]

    assert "workflow_dispatch:" in on_block
    assert "version:" in on_block
    assert "default: 0.0.0-dev" in on_block
    assert re.search(r'tags: \["cava-v\*"\]', on_block)
    assert "pull_request" not in TEXT


def test_the_token_is_read_only_and_nothing_uses_secrets() -> None:
    assert re.search(r"^permissions:\n  contents: read\n", TEXT, re.MULTILINE)
    assert "secrets." not in TEXT
    assert not re.search(r"^\s+[a-z-]+: write\s*$", TEXT, re.MULTILINE)


def test_the_version_is_validated_before_anything_is_built() -> None:
    assert r"'^\d+\.\d+\.\d+([-.][0-9A-Za-z.]+)?$'" in TEXT
    assert "Invalid version" in TEXT
    assert position("Invalid version") < position("pyinstaller packaging/cava.spec")
    assert "cava-v" in TEXT


def test_it_works_inside_the_cava_folder() -> None:
    assert re.search(r"defaults:\n\s+run:\n\s+working-directory: cava", TEXT)


def test_the_actions_are_pinned_to_the_versions_of_the_plan() -> None:
    assert "actions/checkout@v7" in TEXT
    assert "astral-sh/setup-uv@v10.4.2" in TEXT
    assert "actions/upload-artifact@v5" in TEXT
    assert "cache-dependency-glob: cava/uv.lock" in TEXT


def test_the_packaging_dependencies_come_from_the_lock_with_the_build_group() -> None:
    assert "uv sync --locked --group build" in TEXT
    assert "uv python install" in TEXT


def test_the_packaging_tests_named_by_the_workflow_exist() -> None:
    match = re.search(r"uv run pytest ([^\n]+)", TEXT)
    assert match is not None
    for target in match.group(1).split():
        if target.startswith("-"):
            continue
        assert (CAVA / target).is_dir(), target


def test_the_build_steps_run_in_order_icon_pyinstaller_smoke_iscc_checksum_upload() -> None:
    order = [
        "packaging/make_icon.py",
        "pyinstaller packaging/cava.spec",
        "CAVA_SMOKE_TEST",
        "iscc",
        "Get-FileHash",
        "actions/upload-artifact",
    ]
    positions = [position(fragment) for fragment in order]

    assert positions == sorted(positions)


def test_the_pyinstaller_command_matches_the_documented_one() -> None:
    assert "uv run pyinstaller packaging/cava.spec --noconfirm --distpath dist --workpath build/pyinstaller" in TEXT


def test_the_icon_is_generated_offscreen() -> None:
    icon_step = TEXT[position("Generate the icon") : position("Build with PyInstaller")]

    assert "QT_QPA_PLATFORM: offscreen" in icon_step


def test_the_smoke_test_uses_a_temp_home_an_offscreen_platform_and_a_120_second_limit() -> None:
    smoke = TEXT[position("Smoke test of the packaged app") : position("Install Inno Setup")]

    assert "$env:CAVA_HOME" in smoke
    assert "RUNNER_TEMP" in smoke
    assert '$env:CAVA_SMOKE_TEST = "1"' in smoke
    assert '$env:QT_QPA_PLATFORM = "offscreen"' in smoke
    assert r"dist\Cava\Cava.exe" in smoke
    assert "WaitForExit(120000)" in smoke
    assert "smoke-result.txt" in smoke
    assert '-ne "OK"' in smoke
    assert "cava.log" in smoke
    assert "throw" in smoke


def test_the_installer_is_built_with_the_version_and_checksummed() -> None:
    assert "choco install innosetup -y --no-progress" in TEXT
    assert "/DAppVersion=$env:APP_VERSION" in TEXT
    assert r"packaging\cava.iss" in TEXT
    assert "Cava-Setup-$env:APP_VERSION.exe" in TEXT
    assert "SHA256" in TEXT
    assert ".sha256" in TEXT


def test_the_artifact_holds_the_installer_and_the_checksum_for_thirty_days() -> None:
    upload = TEXT[position("actions/upload-artifact") :]

    assert "cava/dist/Cava-Setup-*.exe" in upload
    assert "cava/dist/Cava-Setup-*.exe.sha256" in upload
    assert "retention-days: 30" in upload
    assert "if-no-files-found: error" in upload


def test_a_tag_build_is_never_cancelled() -> None:
    assert "group: cava-package-${{ github.ref }}" in TEXT
    assert "cancel-in-progress: false" in TEXT


def test_there_is_no_signing_and_no_release_upload() -> None:
    lowered = TEXT.lower()

    assert "signtool" not in lowered
    assert "gh release" not in lowered
    assert "action-gh-release" not in lowered
    assert "softprops" not in lowered


def test_the_ci_workflow_that_verifies_cava_still_exists_next_to_it() -> None:
    assert (REPOSITORY / ".github" / "workflows" / "cava-ci.yml").is_file()


def test_the_workflow_file_is_utf8_without_tabs() -> None:
    assert "\t" not in TEXT
