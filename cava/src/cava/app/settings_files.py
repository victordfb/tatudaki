import contextlib
import json
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cava.app.alert_settings import default_alert_settings, load_alert_settings, parse_alert_settings
from cava.app.app_paths import AppPaths
from cava.app.monitoring_settings import (
    default_monitoring_settings,
    load_monitoring_settings,
    parse_monitoring_settings,
)
from cava.app.shipping_settings import load_shipping_settings, parse_shipping_settings
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.domain.alert_thresholds import DEFAULT_THRESHOLDS
from cava.desktop.browser_port import AutostartPort
from cava.desktop.messages import (
    INVALID_VALUE,
    READ_ONLY_CHEAPER,
    READ_ONLY_KAFKA,
    READ_ONLY_LOW_WINDOW,
    READ_ONLY_MIN_HISTORY,
    SETTINGS_NOT_SAVED,
    SHIPPING_FILE_BROKEN,
)
from cava.desktop.settings_port import (
    FieldName,
    FieldProblem,
    NotSaved,
    Saved,
    SaveOutcome,
    SettingsForm,
    SettingsOverview,
    form_problems,
    normalize_cep,
)

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Texts:
    shipping: str | None  # None: the file is malformed and the form has no CEP to put in it
    monitoring: str
    alerts: str


class FileSettingsGateway:
    """The three settings files behind the Settings screen and the first-run wizard.

    Validation reuses the `parse_*` functions of the loaders on the exact text that would be written.
    """

    def __init__(self, paths: AppPaths, autostart: AutostartPort | None = None) -> None:
        self._paths = paths
        self._autostart = autostart

    def load(self) -> SettingsOverview:
        problems: list[str] = []
        monitoring = default_monitoring_settings()
        if self._paths.monitoring_settings.is_file():
            match load_monitoring_settings(self._paths.monitoring_settings):
                case Ok(loaded):
                    monitoring = loaded
                case Err(rejected):
                    problems.append(rejected.message)
        alerts = default_alert_settings()
        match load_alert_settings(self._paths.alert_settings):
            case Ok(loaded_alerts):
                alerts = loaded_alerts
            case Err(rejected_alerts):
                problems.append(rejected_alerts.message)
        cep, rules, estimates = "", 0, 0
        if self._paths.shipping_settings.is_file():
            match load_shipping_settings(self._paths.shipping_settings):
                case Ok(shipping):
                    cep = "" if shipping.workshop_cep is None else shipping.workshop_cep.digits
                    rules, estimates = len(shipping.rates), len(shipping.estimates)
                case Err(rejected_shipping):
                    problems.append(rejected_shipping.message)
        form = SettingsForm(
            workshop_cep=cep,
            run_times=tuple(run_time.strftime("%H:%M") for run_time in monitoring.run_times.times),
            windows_notifications="windows" in alerts.enabled_channels,
            autostart=None if self._autostart is None else self._autostart.is_enabled(),
            shipping_rule_count=rules,
            shipping_estimate_count=estimates,
        )
        return SettingsOverview(
            form,
            self._paths.data_directory,
            self._paths.shipping_settings,
            _read_only_rows(),
            tuple(problems),
        )

    def validate(self, form: SettingsForm) -> tuple[FieldProblem, ...]:
        problems = list(form_problems(form))
        texts = self._texts(form)
        failures: list[tuple[FieldName, str]] = []
        if isinstance(texts, FieldProblem):
            return (*problems, texts)
        if texts.shipping is not None and isinstance(parse_shipping_settings(texts.shipping), Err):
            failures.append(("workshop_cep", _reason(parse_shipping_settings(texts.shipping))))
        if isinstance(parse_monitoring_settings(texts.monitoring), Err):
            failures.append(("run_times", _reason(parse_monitoring_settings(texts.monitoring))))
        if isinstance(parse_alert_settings(texts.alerts), Err):
            failures.append(("windows_notifications", _reason(parse_alert_settings(texts.alerts))))
        already = {problem.field for problem in problems}
        problems.extend(
            FieldProblem(name, INVALID_VALUE.format(reason=reason)) for name, reason in failures if name not in already
        )
        return tuple(problems)

    def save(self, form: SettingsForm) -> SaveOutcome:
        problems = self.validate(form)
        if problems:
            return NotSaved(problems)
        texts = self._texts(form)
        assert isinstance(texts, _Texts)
        try:
            self._paths.data_directory.mkdir(parents=True, exist_ok=True)
            if texts.shipping is not None:
                _write_atomically(self._paths.shipping_settings, texts.shipping)
            _write_atomically(self._paths.monitoring_settings, texts.monitoring)
            _write_atomically(self._paths.alert_settings, texts.alerts)
            self._apply_autostart(form.autostart)
        except OSError as error:
            _logger.exception("The settings could not be written")
            reason = error.strerror or str(error)
            return NotSaved((FieldProblem("general", SETTINGS_NOT_SAVED.format(reason=reason)),))
        return Saved()

    def _apply_autostart(self, wanted: bool | None) -> None:
        if self._autostart is not None and wanted is not None and self._autostart.is_enabled() != wanted:
            self._autostart.set_enabled(wanted)

    def _texts(self, form: SettingsForm) -> _Texts | FieldProblem:
        cep = normalize_cep(form.workshop_cep)
        shipping = self._shipping_text(cep)
        if isinstance(shipping, FieldProblem):
            return shipping
        channels = ["windows"] if form.windows_notifications else []
        return _Texts(shipping, _json({"run_times": list(form.run_times)}), _json({"enabled_channels": channels}))

    def _shipping_text(self, cep: str) -> str | FieldProblem | None:
        """The CEP goes into the current file with its rules and estimates carried over untouched."""
        path = self._paths.shipping_settings
        if not path.is_file():
            return _json({"workshop_cep": cep, "rules": [], "estimates": []})
        current = _current_shipping(path)
        if current is None:
            return FieldProblem("workshop_cep", SHIPPING_FILE_BROKEN) if cep else None
        return _json({"workshop_cep": cep, "rules": current["rules"], "estimates": current["estimates"]})


def _current_shipping(path: Path) -> dict[str, Any] | None:
    if isinstance(load_shipping_settings(path), Err):
        return None
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8-sig"))
    return document


def _reason(outcome: object) -> str:
    return str(getattr(getattr(outcome, "error", None), "reason", outcome))


def _json(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def _write_atomically(path: Path, text: str) -> None:
    """A temp file in the same folder, flushed to disk, then renamed over the target."""
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            temp_path.unlink()
        raise


def _read_only_rows() -> tuple[tuple[str, str], ...]:
    thresholds = DEFAULT_THRESHOLDS
    return (
        ("list_cheaper", READ_ONLY_CHEAPER.format(percent=thresholds.list_cheaper_percent)),
        ("low_window", READ_ONLY_LOW_WINDOW.format(days=thresholds.low_window_days)),
        ("min_history", READ_ONLY_MIN_HISTORY.format(days=thresholds.low_min_history_days)),
        ("kafka", READ_ONLY_KAFKA),
    )
