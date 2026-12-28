import json
import re
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from typing import Any

from cava.core.monitoring.domain.schedule import RunTimes
from cava.core.shared_kernel.result import Err, Ok, Result

_TIME_OF_DAY = re.compile(r"(?P<hour>[01][0-9]|2[0-3]):(?P<minute>[0-5][0-9])")


@dataclass(frozen=True, slots=True)
class MonitoringSettings:
    run_times: RunTimes


@dataclass(frozen=True, slots=True)
class MonitoringSettingsRejected:
    source: str  # file path or "<text>"
    reason: str

    @property
    def message(self) -> str:
        return f"{self.source}: {self.reason}"


def default_monitoring_settings() -> MonitoringSettings:
    return MonitoringSettings(RunTimes.default())


def load_monitoring_settings(path: Path | str) -> Result[MonitoringSettings, MonitoringSettingsRejected]:
    settings_path = Path(path)
    try:
        text = settings_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return Err(MonitoringSettingsRejected(str(settings_path), "cannot read the file: it is not valid UTF-8"))
    except OSError as error:
        reason = error.strerror or str(error)
        return Err(MonitoringSettingsRejected(str(settings_path), f"cannot read the file: {reason}"))
    return parse_monitoring_settings(text, source=str(settings_path))


def parse_monitoring_settings(
    text: str, source: str = "<text>"
) -> Result[MonitoringSettings, MonitoringSettingsRejected]:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as invalid_json:
        return Err(MonitoringSettingsRejected(source, f"invalid JSON: {invalid_json}"))
    match _run_times_from(document):
        case Ok(run_times):
            return Ok(MonitoringSettings(run_times))
        case Err(reason):
            return Err(MonitoringSettingsRejected(source, reason))


def _run_times_from(document: Any) -> Result[RunTimes, str]:
    if not isinstance(document, dict):
        return Err("the document must be an object")
    for key in document:
        if key != "run_times":
            return Err(f"unknown key '{key}' in the document")
    if "run_times" not in document:
        return Err("missing key 'run_times' in the document")
    entries = document["run_times"]
    if not isinstance(entries, list):
        return Err("'run_times' in the document must be a list")
    if not entries:
        return Err("'run_times' in the document needs at least one time")
    times: list[time] = []
    for index, entry in enumerate(entries):
        match _time_from(entry, f"run_times[{index}]"):
            case Err(reason):
                return Err(reason)
            case Ok(run_time):
                if run_time in times:
                    return Err(f"duplicate time '{entry}' in run_times[{index}]")
                times.append(run_time)
    return Ok(RunTimes(tuple(times)))


def _time_from(entry: Any, where: str) -> Result[time, str]:
    if not isinstance(entry, str):
        return Err(f'{where} must be a string like "08:00"')
    matched = _TIME_OF_DAY.fullmatch(entry)
    if matched is None:
        return Err(f'{where} must be a time of day as "HH:MM" from 00:00 to 23:59, got "{entry}"')
    return Ok(time(int(matched["hour"]), int(matched["minute"])))
