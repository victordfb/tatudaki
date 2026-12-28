import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from cava.app.alert_settings import load_alert_settings
from cava.app.app_paths import AppPaths
from cava.app.monitoring_settings import load_monitoring_settings
from cava.app.settings_files import FileSettingsGateway
from cava.app.shipping_settings import load_shipping_settings
from cava.core.shared_kernel.result import Ok
from cava.desktop.messages import (
    BAD_RUN_TIME,
    CEP_INVALID,
    DUPLICATE_RUN_TIME,
    NO_RUN_TIMES,
    SETTINGS_NOT_SAVED,
    SHIPPING_FILE_BROKEN,
)
from cava.desktop.settings_port import FieldProblem, NotSaved, Saved, SettingsForm

SHIPPING: dict[str, Any] = {
    "workshop_cep": "01310100",
    "rules": [
        {"source": "Pichau", "fee_per_order": "29.90", "free_from": "500.00"},
        {"source": "Kabum", "fee_per_item": "10.00"},
    ],
    "estimates": [
        {"source": "Terabyte", "fee": "45.00", "handling_business_days": 0, "shipping_business_days": 6},
    ],
}
FILES = ("shipping_settings", "monitoring_settings", "alert_settings")


class FakeAutostart:
    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled
        self.sets: list[bool] = []

    def is_enabled(self) -> bool:
        return self.enabled

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.sets.append(enabled)


def a_form(**changes: Any) -> SettingsForm:
    base = SettingsForm("01310100", ("09:00", "21:30"), True, None)
    return replace(base, **changes)


def write_shipping(paths: AppPaths, document: Any = None) -> None:
    paths.data_directory.mkdir(parents=True, exist_ok=True)
    paths.shipping_settings.write_text(json.dumps(SHIPPING if document is None else document), encoding="utf-8")


def snapshot(paths: AppPaths) -> dict[str, tuple[bytes, int] | None]:
    result: dict[str, tuple[bytes, int] | None] = {}
    for name in FILES:
        path: Path = getattr(paths, name)
        result[name] = (path.read_bytes(), path.stat().st_mtime_ns) if path.exists() else None
    return result


@pytest.fixture
def paths(tmp_path: Path) -> AppPaths:
    return AppPaths(tmp_path / "data")


def test_loading_an_empty_folder_gives_the_defaults_and_an_empty_cep(paths: AppPaths) -> None:
    overview = FileSettingsGateway(paths).load()

    assert overview.form.workshop_cep == ""
    assert overview.form.shipping_rule_count == 0
    assert overview.form.shipping_estimate_count == 0
    assert overview.form.run_times
    assert overview.form.windows_notifications is True
    assert overview.problems == ()
    assert overview.data_directory == paths.data_directory
    assert overview.shipping_file == paths.shipping_settings


def test_loading_reads_the_three_files_and_counts_rules_and_estimates(paths: AppPaths) -> None:
    write_shipping(paths)
    paths.monitoring_settings.write_text(json.dumps({"run_times": ["07:15", "19:00"]}), encoding="utf-8")
    paths.alert_settings.write_text(json.dumps({"enabled_channels": []}), encoding="utf-8")

    form = FileSettingsGateway(paths).load().form

    assert form == SettingsForm("01310100", ("07:15", "19:00"), False, None, 2, 1)


def test_loading_an_empty_cep_gives_an_empty_string(paths: AppPaths) -> None:
    write_shipping(paths, {**SHIPPING, "workshop_cep": ""})

    form = FileSettingsGateway(paths).load().form

    assert form.workshop_cep == ""
    assert form.shipping_rule_count == 2


def test_loading_reports_each_malformed_file_as_a_problem(paths: AppPaths) -> None:
    paths.data_directory.mkdir(parents=True)
    paths.shipping_settings.write_text("{", encoding="utf-8")
    paths.monitoring_settings.write_text("[", encoding="utf-8")
    paths.alert_settings.write_text("[", encoding="utf-8")

    overview = FileSettingsGateway(paths).load()

    assert len(overview.problems) == 3
    assert overview.form.workshop_cep == ""


def test_autostart_is_none_without_an_adapter_and_follows_the_adapter_otherwise(paths: AppPaths) -> None:
    assert FileSettingsGateway(paths).load().form.autostart is None
    assert FileSettingsGateway(paths, FakeAutostart(True)).load().form.autostart is True
    assert FileSettingsGateway(paths, FakeAutostart(False)).load().form.autostart is False


def test_the_read_only_rows_come_from_the_domain_constants(paths: AppPaths) -> None:
    rows = FileSettingsGateway(paths).load().read_only

    assert [text for _name, text in rows] == [
        "Alerta de lista mais barata: 3%",
        "Mínima histórica: janela de 90 dias",
        "Histórico mínimo: 14 dias",
        "Kafka: desativado (disponível a partir do marco M7)",
    ]


def test_a_valid_form_is_saved_and_read_back_by_the_real_loaders(paths: AppPaths) -> None:
    gateway = FileSettingsGateway(paths)
    form = a_form(run_times=("06:30", "18:45"), windows_notifications=False)

    assert gateway.save(form) == Saved()

    shipping = load_shipping_settings(paths.shipping_settings)
    monitoring = load_monitoring_settings(paths.monitoring_settings)
    alerts = load_alert_settings(paths.alert_settings)
    assert isinstance(shipping, Ok)
    assert isinstance(monitoring, Ok)
    assert isinstance(alerts, Ok)
    assert shipping.value.workshop_cep is not None
    assert shipping.value.workshop_cep.digits == "01310100"
    assert [t.strftime("%H:%M") for t in monitoring.value.run_times.times] == ["06:30", "18:45"]
    assert "windows" not in alerts.value.enabled_channels
    assert gateway.load().form == replace(form, shipping_rule_count=0, shipping_estimate_count=0)


def test_a_fresh_save_seeds_empty_rules_and_estimates(paths: AppPaths) -> None:
    FileSettingsGateway(paths).save(a_form(workshop_cep=""))

    document = json.loads(paths.shipping_settings.read_text(encoding="utf-8"))
    assert document == {"workshop_cep": "", "rules": [], "estimates": []}


def test_the_windows_channel_is_written_when_on(paths: AppPaths) -> None:
    FileSettingsGateway(paths).save(a_form(windows_notifications=True))

    assert json.loads(paths.alert_settings.read_text(encoding="utf-8")) == {"enabled_channels": ["windows"]}


def test_the_files_are_utf8_indented_two_with_a_trailing_newline_and_no_crlf(paths: AppPaths) -> None:
    FileSettingsGateway(paths).save(a_form())

    for name in FILES:
        raw = getattr(paths, name).read_bytes()
        assert raw.endswith(b"\n")
        assert b"\r" not in raw
        raw.decode("utf-8")
    assert b'\n  "run_times"' in paths.monitoring_settings.read_bytes()


def test_saving_leaves_no_temp_file_behind(paths: AppPaths) -> None:
    FileSettingsGateway(paths).save(a_form())

    assert sorted(path.name for path in paths.data_directory.iterdir()) == [
        "alert-settings.json",
        "monitoring-settings.json",
        "shipping-settings.json",
    ]


def test_the_cep_typed_with_a_dash_or_a_space_is_stored_as_digits(paths: AppPaths) -> None:
    gateway = FileSettingsGateway(paths)

    assert gateway.save(a_form(workshop_cep="01310-100")) == Saved()
    assert gateway.load().form.workshop_cep == "01310100"
    assert gateway.save(a_form(workshop_cep=" 01310 100 ")) == Saved()
    assert gateway.load().form.workshop_cep == "01310100"


@pytest.mark.parametrize("cep", ["abc", "1234", "123456789", "0131010a", "01310.100", "01310/100"])
def test_any_other_cep_is_refused_with_the_pt_br_message_and_nothing_is_written(paths: AppPaths, cep: str) -> None:
    write_shipping(paths)
    paths.monitoring_settings.write_text(json.dumps({"run_times": ["09:00"]}), encoding="utf-8")
    paths.alert_settings.write_text(json.dumps({"enabled_channels": []}), encoding="utf-8")
    before = snapshot(paths)

    outcome = FileSettingsGateway(paths).save(a_form(workshop_cep=cep))

    assert outcome == NotSaved((FieldProblem("workshop_cep", CEP_INVALID),))
    assert snapshot(paths) == before


def test_a_refused_save_on_an_empty_folder_creates_no_file(paths: AppPaths) -> None:
    outcome = FileSettingsGateway(paths).save(a_form(workshop_cep="1234"))

    assert isinstance(outcome, NotSaved)
    assert not paths.data_directory.exists() or list(paths.data_directory.iterdir()) == []


@pytest.mark.parametrize(
    ("times", "message"),
    [
        (("25:00",), BAD_RUN_TIME),
        (("8:00",), BAD_RUN_TIME),
        (("09:60",), BAD_RUN_TIME),
        (("09:00", "abc"), BAD_RUN_TIME),
        (("09:00:00",), BAD_RUN_TIME),
        ((), NO_RUN_TIMES),
        (("09:00", "09:00"), DUPLICATE_RUN_TIME.format(time="09:00")),
    ],
)
def test_bad_run_times_are_refused_with_the_pt_br_message_and_nothing_is_written(
    paths: AppPaths, times: tuple[str, ...], message: str
) -> None:
    write_shipping(paths)
    before = snapshot(paths)

    outcome = FileSettingsGateway(paths).save(a_form(run_times=times))

    assert outcome == NotSaved((FieldProblem("run_times", message),))
    assert snapshot(paths) == before


def test_both_a_bad_cep_and_a_bad_time_are_reported_together(paths: AppPaths) -> None:
    problems = FileSettingsGateway(paths).validate(a_form(workshop_cep="abc", run_times=("25:00",)))

    assert {problem.field for problem in problems} == {"workshop_cep", "run_times"}


def test_validate_writes_nothing_and_accepts_a_good_form(paths: AppPaths) -> None:
    assert FileSettingsGateway(paths).validate(a_form()) == ()
    assert not paths.data_directory.exists()


def test_saving_only_the_cep_keeps_the_rules_and_estimates_of_the_file(paths: AppPaths) -> None:
    write_shipping(paths)

    assert FileSettingsGateway(paths).save(a_form(workshop_cep="30130-010")) == Saved()

    document = json.loads(paths.shipping_settings.read_text(encoding="utf-8"))
    assert document["workshop_cep"] == "30130010"
    assert document["rules"] == SHIPPING["rules"]
    assert document["estimates"] == SHIPPING["estimates"]


def test_clearing_the_cep_keeps_the_rules(paths: AppPaths) -> None:
    write_shipping(paths)

    assert FileSettingsGateway(paths).save(a_form(workshop_cep="")) == Saved()

    document = json.loads(paths.shipping_settings.read_text(encoding="utf-8"))
    assert document["workshop_cep"] == ""
    assert document["rules"] == SHIPPING["rules"]


def test_a_shipping_file_with_a_bom_is_carried_over(paths: AppPaths) -> None:
    paths.data_directory.mkdir(parents=True)
    paths.shipping_settings.write_bytes(b"\xef\xbb\xbf" + json.dumps(SHIPPING).encode("utf-8"))

    assert FileSettingsGateway(paths).save(a_form()) == Saved()

    assert json.loads(paths.shipping_settings.read_text(encoding="utf-8"))["rules"] == SHIPPING["rules"]


def test_a_malformed_shipping_file_with_a_cep_refuses_the_save_and_writes_nothing(paths: AppPaths) -> None:
    paths.data_directory.mkdir(parents=True)
    paths.shipping_settings.write_text("{not json", encoding="utf-8")
    before = snapshot(paths)

    outcome = FileSettingsGateway(paths).save(a_form(workshop_cep="01310100"))

    assert outcome == NotSaved((FieldProblem("workshop_cep", SHIPPING_FILE_BROKEN),))
    assert snapshot(paths) == before
    assert "shipping-settings.json" in SHIPPING_FILE_BROKEN


def test_a_malformed_shipping_file_with_an_empty_cep_is_skipped_and_the_other_files_are_written(
    paths: AppPaths,
) -> None:
    paths.data_directory.mkdir(parents=True)
    paths.shipping_settings.write_text("{not json", encoding="utf-8")

    outcome = FileSettingsGateway(paths).save(a_form(workshop_cep="", run_times=("10:00",)))

    assert outcome == Saved()
    assert paths.shipping_settings.read_text(encoding="utf-8") == "{not json"
    assert json.loads(paths.monitoring_settings.read_text(encoding="utf-8")) == {"run_times": ["10:00"]}
    assert paths.alert_settings.exists()


def test_a_failing_replace_gives_a_pt_br_message_and_leaves_the_old_file_intact(
    paths: AppPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_shipping(paths)
    before = paths.shipping_settings.read_bytes()

    def failing(source: Any, destination: Any) -> None:
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", failing)

    outcome = FileSettingsGateway(paths).save(a_form(workshop_cep="30130010"))

    assert isinstance(outcome, NotSaved)
    problem = outcome.problems[0]
    assert problem.field == "general"
    assert problem.message == SETTINGS_NOT_SAVED.format(reason="Permission denied")
    assert paths.shipping_settings.read_bytes() == before
    assert not [path for path in paths.data_directory.iterdir() if path.suffix == ".tmp"]


def test_a_failure_on_a_later_file_is_not_rolled_back_across_files(
    paths: AppPaths, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_shipping(paths)
    real_replace = os.replace

    def fail_on_alerts(source: Any, destination: Any) -> None:
        if Path(destination).name == "alert-settings.json":
            raise OSError(28, "No space left on device")
        real_replace(source, destination)

    monkeypatch.setattr(os, "replace", fail_on_alerts)

    outcome = FileSettingsGateway(paths).save(a_form(workshop_cep="30130010", run_times=("11:00",)))

    assert isinstance(outcome, NotSaved)
    assert json.loads(paths.shipping_settings.read_text(encoding="utf-8"))["workshop_cep"] == "30130010"
    assert json.loads(paths.monitoring_settings.read_text(encoding="utf-8")) == {"run_times": ["11:00"]}
    assert not paths.alert_settings.exists()


def test_save_always_rewrites_the_three_files(paths: AppPaths) -> None:
    gateway = FileSettingsGateway(paths)
    gateway.save(a_form())
    first = snapshot(paths)

    gateway.save(a_form())

    second = snapshot(paths)
    assert {name: value[0] for name, value in second.items() if value} == {
        name: value[0] for name, value in first.items() if value
    }
    assert all(second[name] is not None for name in FILES)


def test_saving_applies_the_autostart_only_when_it_changes(paths: AppPaths) -> None:
    autostart = FakeAutostart(False)
    gateway = FileSettingsGateway(paths, autostart)

    gateway.save(a_form(autostart=True))
    gateway.save(a_form(autostart=True))
    gateway.save(a_form(autostart=False))

    assert autostart.sets == [True, False]


def test_an_unavailable_autostart_is_never_touched(paths: AppPaths) -> None:
    autostart = FakeAutostart(True)

    FileSettingsGateway(paths, autostart).save(a_form(autostart=None))
    FileSettingsGateway(paths).save(a_form(autostart=True))

    assert autostart.sets == []


def test_autostart_is_not_applied_when_the_form_is_refused(paths: AppPaths) -> None:
    autostart = FakeAutostart(False)

    FileSettingsGateway(paths, autostart).save(a_form(workshop_cep="abc", autostart=True))

    assert autostart.sets == []


def test_a_data_folder_with_a_non_ascii_path_round_trips(tmp_path: Path) -> None:
    accented = AppPaths(tmp_path / "João da Silva" / "Cava")

    assert FileSettingsGateway(accented).save(a_form()) == Saved()

    assert FileSettingsGateway(accented).load().form.workshop_cep == "01310100"
