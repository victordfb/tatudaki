import json
from datetime import time
from pathlib import Path

import pytest

from cava.app.monitoring_settings import (
    MonitoringSettings,
    MonitoringSettingsRejected,
    default_monitoring_settings,
    load_monitoring_settings,
    parse_monitoring_settings,
)
from cava.core.monitoring.domain.schedule import RunTimes
from cava.core.shared_kernel.result import Err, Ok

EXAMPLE_FILE = Path(__file__).parents[3] / "monitoring-settings.example.json"


def rejection(text: str) -> str:
    result = parse_monitoring_settings(text)
    assert isinstance(result, Err), result
    assert isinstance(result.error, MonitoringSettingsRejected)
    return result.error.message


def test_the_default_times_are_eight_eleven_fourteen_seventeen_and_twenty() -> None:
    assert default_monitoring_settings().run_times.times == (time(8), time(11), time(14), time(17), time(20))


def test_a_file_with_two_times_gives_them_sorted() -> None:
    result = parse_monitoring_settings(json.dumps({"run_times": ["21:00", "09:30"]}))

    assert result == Ok(MonitoringSettings(RunTimes((time(9, 30), time(21)))))
    assert isinstance(result, Ok)
    assert result.value.run_times.times == (time(9, 30), time(21))


@pytest.mark.parametrize("entry", ["00:00", "23:59"])
def test_the_edges_of_the_day_are_valid(entry: str) -> None:
    result = parse_monitoring_settings(json.dumps({"run_times": [entry]}))

    assert isinstance(result, Ok)


@pytest.mark.parametrize(
    "entry", ["9:30", "24:00", "09:60", "09:5", "09-30", "09:30:00", " 09:30", "9h30", "", "ab:cd"]
)
def test_a_time_that_is_not_hh_mm_is_rejected_naming_its_place(entry: str) -> None:
    message = rejection(json.dumps({"run_times": ["08:00", entry]}))

    assert "run_times[1]" in message
    assert "HH:MM" in message


def test_the_same_time_twice_is_rejected() -> None:
    message = rejection(json.dumps({"run_times": ["08:00", "11:00", "08:00"]}))

    assert "duplicate" in message
    assert "08:00" in message
    assert "run_times[2]" in message


def test_an_empty_list_is_rejected() -> None:
    assert "at least one" in rejection(json.dumps({"run_times": []}))


@pytest.mark.parametrize("entry", [800, None, True, ["08:00"], {"at": "08:00"}, 8.5])
def test_a_time_that_is_not_a_string_is_rejected(entry: object) -> None:
    message = rejection(json.dumps({"run_times": [entry]}))

    assert "run_times[0]" in message
    assert "string" in message


@pytest.mark.parametrize("value", ["08:00", 8, None, {"a": 1}])
def test_run_times_that_is_not_a_list_is_rejected(value: object) -> None:
    assert "must be a list" in rejection(json.dumps({"run_times": value}))


def test_an_unknown_key_is_rejected() -> None:
    message = rejection(json.dumps({"run_times": ["08:00"], "tick_seconds": 10}))

    assert "unknown key" in message
    assert "tick_seconds" in message


def test_a_missing_run_times_is_rejected() -> None:
    assert "missing key 'run_times'" in rejection("{}")


@pytest.mark.parametrize("text", ['["08:00"]', '"08:00"', "3", "null"])
def test_a_document_that_is_not_an_object_is_rejected(text: str) -> None:
    assert "must be an object" in rejection(text)


@pytest.mark.parametrize("text", ["", "{", '{"run_times": ["08:00"],}', "not json"])
def test_invalid_json_is_rejected_with_a_message_and_never_an_exception(text: str) -> None:
    assert "invalid JSON" in rejection(text)


def test_the_message_starts_with_where_it_came_from() -> None:
    result = parse_monitoring_settings("{", source="settings.json")

    assert isinstance(result, Err)
    assert result.error.source == "settings.json"
    assert result.error.message.startswith("settings.json: ")


def test_a_file_is_read_as_utf_8_whatever_the_line_endings(tmp_path: Path) -> None:
    path = tmp_path / "monitoring-settings.json"
    path.write_bytes(b'{\r\n  "run_times": ["09:30", "21:00"]\r\n}\r\n')

    result = load_monitoring_settings(path)

    assert isinstance(result, Ok)
    assert result.value.run_times.times == (time(9, 30), time(21))


def test_a_file_that_is_not_utf_8_is_an_error_result_and_never_an_exception(tmp_path: Path) -> None:
    path = tmp_path / "monitoring-settings.json"
    path.write_bytes(b'{"run_times": ["09:30"]}\xff')

    result = load_monitoring_settings(path)

    assert isinstance(result, Err)
    assert result.error.source == str(path)


def test_a_missing_file_is_an_error_naming_the_path(tmp_path: Path) -> None:
    path = tmp_path / "nowhere.json"

    result = load_monitoring_settings(path)

    assert isinstance(result, Err)
    assert result.error.source == str(path)
    assert "cannot read the file" in result.error.message


def test_a_directory_instead_of_a_file_is_an_error_result(tmp_path: Path) -> None:
    result = load_monitoring_settings(tmp_path)

    assert isinstance(result, Err)
    assert "cannot read the file" in result.error.message


def test_the_path_can_be_given_as_text(tmp_path: Path) -> None:
    path = tmp_path / "monitoring-settings.json"
    path.write_text('{"run_times": ["10:15"]}', encoding="utf-8")

    result = load_monitoring_settings(str(path))

    assert isinstance(result, Ok)
    assert result.value.run_times.times == (time(10, 15),)


def test_the_example_file_holds_the_default_times() -> None:
    result = load_monitoring_settings(EXAMPLE_FILE)

    assert result == Ok(default_monitoring_settings())
