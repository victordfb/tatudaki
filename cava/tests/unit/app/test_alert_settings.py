import json
from pathlib import Path

import pytest

from cava.app.alert_settings import (
    KNOWN_CHANNELS,
    AlertSettings,
    AlertSettingsRejected,
    default_alert_settings,
    load_alert_settings,
    parse_alert_settings,
)
from cava.core.shared_kernel.result import Err, Ok

EXAMPLE_FILE = Path(__file__).parents[3] / "alert-settings.example.json"


def rejection(text: str) -> str:
    result = parse_alert_settings(text)
    assert isinstance(result, Err), result
    assert isinstance(result.error, AlertSettingsRejected)
    return result.error.message


def test_the_default_enables_the_windows_channel() -> None:
    assert default_alert_settings() == AlertSettings(("windows",))
    assert KNOWN_CHANNELS == ("windows",)


@pytest.mark.parametrize("channels", [[], ["windows"]])
def test_an_empty_list_means_in_app_only_and_windows_is_accepted(channels: list[str]) -> None:
    assert parse_alert_settings(json.dumps({"enabled_channels": channels})) == Ok(AlertSettings(tuple(channels)))


def test_a_missing_file_means_the_default(tmp_path: Path) -> None:
    assert load_alert_settings(tmp_path / "alert-settings.json") == Ok(default_alert_settings())


def test_a_file_is_read_as_utf8_with_or_without_a_byte_order_mark(tmp_path: Path) -> None:
    plain, marked = tmp_path / "plain.json", tmp_path / "marked.json"
    plain.write_text('{"enabled_channels": []}', encoding="utf-8")
    marked.write_text('{"enabled_channels": []}', encoding="utf-8-sig")

    assert load_alert_settings(plain) == Ok(AlertSettings(()))
    assert load_alert_settings(str(marked)) == Ok(AlertSettings(()))


def test_the_example_file_is_valid_and_enables_windows() -> None:
    assert EXAMPLE_FILE.exists()  # a missing file would pass as the default
    assert load_alert_settings(EXAMPLE_FILE) == Ok(AlertSettings(("windows",)))


def test_a_file_that_is_not_json_is_rejected_naming_the_file(tmp_path: Path) -> None:
    path = tmp_path / "alert-settings.json"
    path.write_text("{not json", encoding="utf-8")

    result = load_alert_settings(path)

    assert isinstance(result, Err)
    assert str(path) in result.error.message
    assert "invalid JSON" in result.error.message


def test_a_file_that_is_not_utf8_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "alert-settings.json"
    path.write_bytes(b'{"enabled_channels": ["\xff\xfe"]}')

    result = load_alert_settings(path)

    assert isinstance(result, Err)
    assert "UTF-8" in result.error.message


def test_a_path_that_cannot_be_read_is_an_error_and_not_the_default(tmp_path: Path) -> None:
    result = load_alert_settings(tmp_path)  # a folder

    assert isinstance(result, Err)
    assert "cannot read the file" in result.error.message


@pytest.mark.parametrize("text", ["[]", '"windows"', "null", "3", "true"])
def test_a_document_that_is_not_an_object_is_rejected(text: str) -> None:
    assert "must be an object" in rejection(text)


def test_an_unknown_key_is_rejected_by_name() -> None:
    message = rejection('{"enabled_channels": [], "channels": []}')

    assert "unknown key 'channels'" in message


def test_a_missing_key_is_rejected() -> None:
    assert "missing key 'enabled_channels'" in rejection("{}")


@pytest.mark.parametrize("value", ['"windows"', "null", "1", "{}", "true"])
def test_a_value_that_is_not_a_list_is_rejected(value: str) -> None:
    assert "must be a list" in rejection(f'{{"enabled_channels": {value}}}')


@pytest.mark.parametrize("entry", ["1", "null", "true", "[]", "{}"])
def test_an_entry_that_is_not_a_string_is_rejected_naming_its_place(entry: str) -> None:
    message = rejection(f'{{"enabled_channels": ["windows", {entry}]}}')

    assert "enabled_channels[1]" in message
    assert "string" in message


@pytest.mark.parametrize("entry", ["telegram", "Windows", "", " windows"])
def test_an_unknown_channel_is_rejected_listing_the_known_ones(entry: str) -> None:
    message = rejection(json.dumps({"enabled_channels": [entry]}))

    assert "unknown channel" in message
    assert "windows" in message


def test_a_duplicate_channel_is_rejected() -> None:
    message = rejection('{"enabled_channels": ["windows", "windows"]}')

    assert "duplicate" in message
    assert "windows" in message


def test_the_rejection_names_its_source() -> None:
    result = parse_alert_settings("{}", source="my-file.json")

    assert isinstance(result, Err)
    assert result.error.message.startswith("my-file.json: ")
    assert AlertSettingsRejected("<text>", "r").message == "<text>: r"
