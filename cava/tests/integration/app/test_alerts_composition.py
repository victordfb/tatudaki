import logging
from pathlib import Path

import pytest

from cava.app.alert_settings import AlertSettings
from cava.app.composition_root import build_alert_channels
from cava.core.alerts.application.commands.mark_alert_seen import MarkAlertSeen
from cava.core.alerts.application.commands.raise_alert import RaiseAlert
from cava.core.alerts.application.commands.reconcile_connector_alerts import ReconcileConnectorAlerts
from cava.core.alerts.application.queries.list_alerts import InvalidAlertQuery, ListAlerts
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel
from cava.core.alerts.infrastructure.windows_toast_channel import WindowsToastChannel
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.monitoring.application.commands.run_monitoring_now import RunMonitoringNow
from cava.core.shared_kernel.result import Err, Ok
from tests.alerts_stack import KABUM, MERCADO_LIVRE, PICHAU, SEARCH, AlertsStack
from tests.monitoring_world import RecordingListener


@pytest.fixture
def stack(tmp_path: Path) -> AlertsStack:
    return AlertsStack(tmp_path / "cava.db")


def test_the_alert_messages_are_registered(stack: AlertsStack) -> None:
    stack.start(PICHAU)

    raised = stack.mediator.send(RaiseAlert("connector_failing", "pichau", "Connector stopped working: Pichau", {}))
    listed = stack.alerts()
    seen = stack.mediator.send(MarkAlertSeen(listed[0].alert_id))
    reconciled = stack.mediator.send(ReconcileConnectorAlerts())

    assert isinstance(raised, Ok)
    assert raised.value.outcome == "raised"
    assert [a.subject for a in listed] == ["pichau"]
    assert isinstance(seen, Ok)
    assert isinstance(reconciled, Ok)
    assert stack.mediator.send(ListAlerts(limit=0)) == Err(InvalidAlertQuery(("the limit must be at least 1, got 0",)))


def test_a_run_whose_source_stops_giving_results_raises_one_alert_through_sqlite_and_the_channel(
    stack: AlertsStack,
) -> None:
    stack.start(PICHAU)
    stack.gives_results(PICHAU, 20)
    stack.run()
    assert stack.alerts() == ()

    stack.gives_nothing(PICHAU)
    stack.run()
    stack.run()

    [alert] = stack.alerts()
    assert (alert.type, alert.subject, alert.title) == (
        "connector_failing",
        "pichau",
        "Connector stopped working: Pichau",
    )
    assert alert.payload["reason"] == "no_results"
    assert [(d.channel_id, d.status) for d in alert.deliveries] == [("windows", "sent")]
    assert len(stack.channel.sent) == 1


def test_a_source_that_asks_for_a_human_raises_the_blocked_alert(stack: AlertsStack) -> None:
    stack.start(MERCADO_LIVRE)
    stack.asks_for_a_human(MERCADO_LIVRE)

    stack.run()

    [alert] = stack.alerts()
    assert (alert.type, alert.subject, alert.title) == (
        "connector_blocked",
        "mercado-livre",
        "Mercado Livre needs a human check",
    )
    assert alert.payload["reason"] == "human_check"
    assert len(stack.channel.sent) == 1


def test_a_skipped_run_does_not_reconcile_and_the_run_that_ends_does(stack: AlertsStack) -> None:
    stack.deferred = True
    stack.start(MERCADO_LIVRE)
    stack.asks_for_a_human(MERCADO_LIVRE)
    stack.mediator.send(CollectOffers((SEARCH,)))  # the stored health is Blocked, no run has told the alerts yet

    first = stack.mediator.send(RunMonitoringNow())
    second = stack.mediator.send(RunMonitoringNow())

    assert isinstance(first, Ok)
    assert isinstance(second, Ok)
    assert (first.value.status, second.value.status) == ("running", "skipped")
    assert stack.alerts() == ()
    assert stack.launcher is not None
    stack.launcher.run_all()
    assert [a.type for a in stack.alerts()] == ["connector_blocked"]


def test_the_alert_is_not_raised_again_after_the_application_restarts(stack: AlertsStack) -> None:
    stack.start(PICHAU)
    stack.gives_results(PICHAU, 3)
    stack.run()
    stack.gives_nothing(PICHAU)
    stack.run()

    stack.restart(PICHAU)
    stack.run()

    assert len(stack.alerts()) == 1
    assert len(stack.channel.sent) == 1


def test_a_recovered_source_clears_its_alert_and_a_new_failure_raises_a_new_one(stack: AlertsStack) -> None:
    stack.start(PICHAU)
    stack.gives_results(PICHAU, 3)
    stack.run()
    stack.gives_nothing(PICHAU)
    stack.run()

    stack.gives_results(PICHAU, 3)
    stack.run()
    recovered = stack.alerts()
    stack.gives_nothing(PICHAU)
    stack.run()

    assert [a.cleared_at is not None for a in recovered] == [True]
    alerts = stack.alerts()
    assert len(alerts) == 2
    assert sorted(a.cleared_at is None for a in alerts) == [False, True]
    assert len(stack.channel.sent) == 2


def test_a_healthy_source_raises_nothing(stack: AlertsStack) -> None:
    stack.start(PICHAU, KABUM)
    stack.gives_results(PICHAU, 2)
    stack.gives_results(KABUM, 2)

    stack.run()
    stack.run()

    assert stack.alerts() == ()
    assert stack.channel.sent == []


def test_an_explicit_run_listener_replaces_the_alerts_listener(stack: AlertsStack) -> None:
    listener = RecordingListener()
    stack.run_listener = listener
    stack.start(MERCADO_LIVRE)
    stack.asks_for_a_human(MERCADO_LIVRE)

    stack.run()

    assert [run.status for run in listener.told] == [stack.last_run_status()]
    assert stack.alerts() == ()
    assert stack.channel.sent == []


def test_a_broken_channel_does_not_hide_the_alert_nor_stop_the_other_channel(stack: AlertsStack) -> None:
    stack.channel.failure = OSError("no powershell")
    other = FakeAlertChannel("other")
    stack.start(MERCADO_LIVRE, extra_channels=(other,))
    stack.asks_for_a_human(MERCADO_LIVRE)

    stack.run()

    assert stack.last_run_status() == "failed"  # the only source asked for a human
    [alert] = stack.alerts()
    assert {(d.channel_id, d.status, d.failure_type) for d in alert.deliveries} == {
        ("windows", "failed", "OSError"),
        ("other", "sent", None),
    }
    assert len(other.sent) == 1


def test_a_database_without_the_alerts_branch_never_breaks_the_run(
    stack: AlertsStack, caplog: pytest.LogCaptureFixture
) -> None:
    stack.start(MERCADO_LIVRE)
    stack.asks_for_a_human(MERCADO_LIVRE)
    from sqlalchemy import text

    with stack.engine.begin() as connection:
        connection.execute(text("DROP TABLE alert_deliveries"))
        connection.execute(text("DROP TABLE alerts"))

    with caplog.at_level(logging.ERROR):
        stack.run()

    assert stack.last_run_status() == "failed"  # the run is what the source made of it, not what the alerts did
    assert any("Could not reconcile" in record.getMessage() for record in caplog.records)


class TestBuildAlertChannels:
    def test_windows_enabled_on_windows_gives_the_toast_channel(self) -> None:
        channels = build_alert_channels(AlertSettings(("windows",)), "win32")

        assert [type(channel) for channel in channels] == [WindowsToastChannel]
        assert [channel.channel_id for channel in channels] == ["windows"]

    @pytest.mark.parametrize("platform", ["darwin", "linux"])
    def test_windows_enabled_elsewhere_is_not_registered_and_warns(
        self, platform: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING):
            channels = build_alert_channels(AlertSettings(("windows",)), platform)

        assert channels == ()
        assert any("windows" in record.getMessage() for record in caplog.records)

    @pytest.mark.parametrize("platform", ["win32", "darwin"])
    def test_in_app_only_gives_no_channel_and_no_warning(self, platform: str, caplog: pytest.LogCaptureFixture) -> None:
        with caplog.at_level(logging.WARNING):
            channels = build_alert_channels(AlertSettings(()), platform)

        assert channels == ()
        assert caplog.records == []

    def test_the_default_platform_is_the_running_one(self) -> None:
        import sys

        channels = build_alert_channels(AlertSettings(("windows",)))

        assert len(channels) == (1 if sys.platform == "win32" else 0)
