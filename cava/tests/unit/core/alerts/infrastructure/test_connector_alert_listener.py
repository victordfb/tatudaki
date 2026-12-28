from uuid import uuid7

import pytest

from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.application.handlers.reconcile_connector_alerts_handler import ReconcileConnectorAlertsHandler
from cava.core.alerts.infrastructure.connector_alert_listener import ConnectorAlertListener
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel, InMemoryAlertRepository
from cava.core.monitoring.application.handlers.monitoring_run_starter import notify
from cava.core.monitoring.application.ports.run_listener import RunListener
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.shared_kernel.clock import FakeClock
from tests.alerts_world import NOW, FakeHealthSource, reading


def a_run(status: str) -> MonitoringRunView:
    skipped = status == "skipped"
    return MonitoringRunView(uuid7(), status, "manual", NOW, None if skipped else NOW, NOW, None, None, None, (), ())


class Fixture:
    def __init__(self, health: FakeHealthSource | None = None) -> None:
        self.health = health or FakeHealthSource(reading("pichau", "Pichau", "failing", "no_results"))
        self.repository = InMemoryAlertRepository()
        self.channel = FakeAlertChannel()
        clock = FakeClock(NOW)
        reconcile = ReconcileConnectorAlertsHandler(
            RaiseAlertHandler(self.repository, [self.channel], clock),
            ClearAlertHandler(self.repository, clock),
            self.health,
        )
        self.listener = ConnectorAlertListener(reconcile)


def test_it_is_a_run_listener() -> None:
    listener: RunListener = Fixture().listener

    assert listener is not None


@pytest.mark.parametrize("status", ["completed", "partially_failed", "failed"])
def test_a_run_that_ended_reconciles_the_alerts(status: str) -> None:
    fixture = Fixture()

    fixture.listener.run_finished(a_run(status))

    assert fixture.health.reads == 1
    assert [a.subject for a in fixture.channel.sent] == ["pichau"]


def test_a_skipped_run_does_not_reconcile() -> None:
    fixture = Fixture()

    fixture.listener.run_finished(a_run("skipped"))

    assert fixture.health.reads == 0
    assert fixture.channel.sent == []


def test_a_failed_run_after_a_failing_source_alerts_once_across_runs() -> None:
    fixture = Fixture()

    for status in ("failed", "failed", "completed"):
        fixture.listener.run_finished(a_run(status))

    assert len(fixture.channel.sent) == 1
    assert len(fixture.repository.list_recent(False, 10)) == 1


def test_an_error_in_the_listener_is_logged_by_notify_and_does_not_escape(caplog: pytest.LogCaptureFixture) -> None:
    class Exploding(FakeHealthSource):
        def current(self):
            raise RuntimeError("health unreadable")

    fixture = Fixture(Exploding())

    with caplog.at_level("ERROR"):
        notify(fixture.listener, a_run("completed"))

    assert any("listener failed" in record.getMessage() for record in caplog.records)
    assert fixture.channel.sent == []
