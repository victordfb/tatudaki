import re

from tests.unit.packaging.packaging_support import PACKAGING, read

ISS = PACKAGING / "cava.iss"
COMMITTED_APP_ID = "{E80E21D3-751D-4FB8-926D-4B4BAD2B3844}"


def section(name: str) -> str:
    text = read(ISS)
    match = re.search(rf"^\[{name}\]\s*$(.*?)(?=^\[|\Z)", text, re.MULTILINE | re.DOTALL)
    assert match is not None, name
    return match.group(1)


def setup_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in section("Setup").splitlines():
        if "=" in line and not line.lstrip().startswith(";"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def test_the_install_is_per_user_without_admin_rights() -> None:
    values = setup_values()

    assert values["PrivilegesRequired"] == "lowest"
    assert values["DefaultDirName"] == r"{autopf}\Cava"


def test_it_is_64_bit_only() -> None:
    values = setup_values()

    assert values["ArchitecturesAllowed"] == "x64compatible"
    assert values["ArchitecturesInstallIn64BitMode"] == "x64compatible"


def test_the_app_id_is_a_braced_guid_with_the_inno_escape() -> None:
    raw = setup_values()["AppId"]

    assert raw.startswith("{{")
    assert re.fullmatch(r"\{\{[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\}", raw)


def test_the_committed_app_id_never_changes_silently() -> None:
    assert setup_values()["AppId"] == "{" + COMMITTED_APP_ID


def test_the_version_and_the_output_name_come_from_the_command_line_define() -> None:
    values = setup_values()

    assert values["AppVersion"] == "{#AppVersion}"
    assert values["OutputBaseFilename"] == "Cava-Setup-{#AppVersion}"
    assert "#ifndef AppVersion" in read(ISS)


def test_the_files_come_from_the_pyinstaller_one_folder_output() -> None:
    files = section("Files")

    assert r'Source: "..\dist\Cava\*"' in files
    assert "recursesubdirs" in files
    assert r"{app}" in files


def test_a_running_app_is_closed_and_not_restarted() -> None:
    values = setup_values()

    assert values["CloseApplications"] == "yes"
    assert values["RestartApplications"] == "no"


def test_the_wizard_is_in_brazilian_portuguese() -> None:
    assert r"compiler:Languages\BrazilianPortuguese.isl" in section("Languages")


def test_the_data_folder_is_never_touched() -> None:
    text = read(ISS)
    code_lines = [line for line in text.splitlines() if not line.lstrip().startswith(";")]
    body = "\n".join(code_lines)

    assert "[UninstallDelete]" not in body
    assert "[InstallDelete]" not in body
    assert "{localappdata}" not in body.lower()
    assert "Local\\Cava" not in body
    assert "DelTree" not in body


def test_the_start_menu_entry_and_the_two_optional_tasks_exist_and_are_off_by_default() -> None:
    tasks = section("Tasks")

    assert r'Name: "{group}\Cava"' in section("Icons")
    assert 'Name: "desktopicon"' in tasks
    assert 'Name: "autostart"' in tasks
    for line in tasks.strip().splitlines():
        assert "Flags: unchecked" in line


def test_the_autostart_task_writes_the_run_value_with_the_background_argument() -> None:
    registry = section("Registry")
    task_line = next(line for line in registry.splitlines() if "Tasks: autostart" in line)

    assert "Root: HKCU" in task_line
    assert r"Software\Microsoft\Windows\CurrentVersion\Run" in task_line
    assert 'ValueName: "Cava"' in task_line
    assert '""{app}\\Cava.exe"" --background' in task_line


def test_the_run_value_of_the_app_is_removed_on_uninstall() -> None:
    assert "uninsdeletevalue" in section("Registry")


def test_the_installer_offers_to_start_cava_after_installing() -> None:
    run = section("Run")

    assert "postinstall" in run
    assert "Iniciar o Cava" in run
    assert "skipifsilent" in run


def test_the_uninstaller_stops_the_tray_app_first_and_hidden() -> None:
    uninstall = section("UninstallRun")

    assert "taskkill" in uninstall
    assert "/im Cava.exe" in uninstall
    assert "runhidden" in uninstall


def test_the_installer_is_not_signed() -> None:
    assert "SignTool" not in read(ISS)
    assert "SignedUninstaller" not in read(ISS)


def test_the_installer_script_is_ascii_clean_of_secrets() -> None:
    assert not re.search(r"(password|secret|token)", read(ISS), re.IGNORECASE)
