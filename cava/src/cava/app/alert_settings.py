import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cava.core.shared_kernel.result import Err, Ok, Result

KNOWN_CHANNELS = ("windows",)


@dataclass(frozen=True, slots=True)
class AlertSettings:
    enabled_channels: tuple[str, ...]  # external channels; the in-app list is always on


@dataclass(frozen=True, slots=True)
class AlertSettingsRejected:
    source: str  # file path or "<text>"
    reason: str

    @property
    def message(self) -> str:
        return f"{self.source}: {self.reason}"


def default_alert_settings() -> AlertSettings:
    return AlertSettings(("windows",))


def load_alert_settings(path: Path | str) -> Result[AlertSettings, AlertSettingsRejected]:
    """A missing file means the default; a file that cannot be read or is invalid is an error."""
    settings_path = Path(path)
    try:
        text = settings_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return Ok(default_alert_settings())
    except UnicodeDecodeError:
        return Err(AlertSettingsRejected(str(settings_path), "cannot read the file: it is not valid UTF-8"))
    except OSError as error:
        reason = error.strerror or str(error)
        return Err(AlertSettingsRejected(str(settings_path), f"cannot read the file: {reason}"))
    return parse_alert_settings(text, source=str(settings_path))


def parse_alert_settings(text: str, source: str = "<text>") -> Result[AlertSettings, AlertSettingsRejected]:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as invalid_json:
        return Err(AlertSettingsRejected(source, f"invalid JSON: {invalid_json}"))
    match _channels_from(document):
        case Ok(channels):
            return Ok(AlertSettings(channels))
        case Err(reason):
            return Err(AlertSettingsRejected(source, reason))


def _channels_from(document: Any) -> Result[tuple[str, ...], str]:
    if not isinstance(document, dict):
        return Err("the document must be an object")
    for key in document:
        if key != "enabled_channels":
            return Err(f"unknown key '{key}' in the document")
    if "enabled_channels" not in document:
        return Err("missing key 'enabled_channels' in the document")
    entries = document["enabled_channels"]
    if not isinstance(entries, list):
        return Err("'enabled_channels' in the document must be a list")
    channels: list[str] = []
    for index, entry in enumerate(entries):
        where = f"enabled_channels[{index}]"
        if not isinstance(entry, str):
            return Err(f'{where} must be a string like "windows"')
        if entry not in KNOWN_CHANNELS:
            return Err(f"{where} is an unknown channel '{entry}'; known channels: {', '.join(KNOWN_CHANNELS)}")
        if entry in channels:
            return Err(f"duplicate channel '{entry}' in {where}")
        channels.append(entry)
    return Ok(tuple(channels))
