import logging

import pytest

from cava.core.alerts.application.commands.reconcile_connector_alerts import (
    AlertRef,
    ConnectorAlertsReconciled,
    ReconcileConnectorAlerts,
)
from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.application.handlers.reconcile_connector_alerts_handler import ReconcileConnectorAlertsHandler
from cava.core.alerts.domain.alert import Alert, AlertType
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel, InMemoryAlertRepository
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Ok
from tests.alerts_world import NOW, FakeHealthSource, reading

FAILING, BLOCKED = AlertType.CONNECTOR_FAILING.value, AlertType.CONNECTOR_BLOCKED.value


class Fixture:
    def __init__(self, health: FakeHealthSource | None = None, repository: InMemoryAlertRepository | None = None):
        self.clock = FakeClock(NOW)
        self.repository = repository or InMemoryAlertRepository()
        self.channel = FakeAlertChannel()
        self.health = health or FakeHealthSource()
        self.handler = ReconcileConnectorAlertsHandler(
            RaiseAlertHandler(self.repository, [self.channel], self.clock),
            ClearAlertHandler(self.repository, self.clock),
            self.health,
        )

    def reconcile(self) -> ConnectorAlertsReconciled:
        result = self.handler.handle(ReconcileConnectorAlerts())
        assert isinstance(result, Ok)
        return result.value

    def open_alerts(self) -> list[tuple[str, str, str]]:
        return sorted((a.type.value, a.subject, a.title) for a in self.repository.list_recent(False, 100) if a.is_open)

    def all_alerts(self) -> tuple[Alert, ...]:
        return self.repository.list_recent(False, 100)


def test_a_failing_source_has_one_failing_alert_with_the_rule_title_and_payload() -> None:
    fixture = Fixture(FakeHealthSource(reading("pichau", "Pichau", "failing", "no_results")))

    result = fixture.reconcile()

    assert result == ConnectorAlertsReconciled((AlertRef(FAILING, "pichau"),), ())
    assert fixture.open_alerts() == [(FAILING, "pichau", "Connector stopped working: Pichau")]
    [alert] = fixture.all_alerts()
    assert alert.payload == {"source": "pichau", "name": "Pichau", "reason": "no_results", "since": NOW.isoformat()}
    assert [a.subject for a in fixture.channel.sent] == ["pichau"]


def test_a_blocked_source_has_one_blocked_alert_with_the_rule_title() -> None:
    fixture = Fixture(FakeHealthSource(reading("mercado-livre", "Mercado Livre", "blocked", "human_check")))

    result = fixture.reconcile()

    assert result == ConnectorAlertsReconciled((AlertRef(BLOCKED, "mercado-livre"),), ())
    assert fixture.open_alerts() == [(BLOCKED, "mercado-livre", "Mercado Livre needs a human check")]
    [alert] = fixture.all_alerts()
    assert alert.payload["reason"] == "human_check"


@pytest.mark.parametrize("health", ["healthy", None])
def test_a_healthy_or_never_read_source_has_no_alert(health: str | None) -> None:
    fixture = Fixture(FakeHealthSource(reading("pichau", "Pichau", health)))

    result = fixture.reconcile()

    assert result == ConnectorAlertsReconciled((), ())
    assert fixture.all_alerts() == ()
    assert fixture.channel.sent == []


def test_a_source_never_read_has_a_none_since_in_the_payload_if_it_were_failing() -> None:
    from cava.core.alerts.application.ports.connector_health_source import ConnectorHealthReading

    fixture = Fixture(FakeHealthSource(ConnectorHealthReading("pichau", "Pichau", "failing", "run_failed", None)))

    fixture.reconcile()

    [alert] = fixture.all_alerts()
    assert alert.payload["since"] is None


def test_running_twice_on_unchanged_health_raises_and_clears_nothing_the_second_time() -> None:
    fixture = Fixture(
        FakeHealthSource(
            reading("pichau", "Pichau", "failing", "no_results"),
            reading("mercado-livre", "Mercado Livre", "blocked", "human_check"),
            reading("kabum", "Kabum", "healthy"),
        )
    )

    first = fixture.reconcile()
    second = fixture.reconcile()

    assert len(first.raised) == 2
    assert second == ConnectorAlertsReconciled((), ())
    assert len(fixture.all_alerts()) == 2
    assert len(fixture.channel.sent) == 2


def test_failing_then_healthy_clears_and_a_later_failure_is_a_new_alert() -> None:
    health = FakeHealthSource(reading("pichau", "Pichau", "failing", "no_results"))
    fixture = Fixture(health)
    fixture.reconcile()

    health.set(reading("pichau", "Pichau", "healthy"))
    recovered = fixture.reconcile()
    health.set(reading("pichau", "Pichau", "failing", "no_results"))
    again = fixture.reconcile()

    assert recovered == ConnectorAlertsReconciled((), (AlertRef(FAILING, "pichau"),))
    assert again == ConnectorAlertsReconciled((AlertRef(FAILING, "pichau"),), ())
    alerts = fixture.all_alerts()
    assert len(alerts) == 2
    assert sorted(a.is_open for a in alerts) == [False, True]
    assert len(fixture.channel.sent) == 2


def test_failing_to_blocked_clears_the_failing_alert_and_raises_the_blocked_one() -> None:
    health = FakeHealthSource(reading("pichau", "Pichau", "failing", "run_failed"))
    fixture = Fixture(health)
    fixture.reconcile()

    health.set(reading("pichau", "Pichau", "blocked", "human_check"))
    result = fixture.reconcile()

    assert result == ConnectorAlertsReconciled((AlertRef(BLOCKED, "pichau"),), (AlertRef(FAILING, "pichau"),))
    assert fixture.open_alerts() == [(BLOCKED, "pichau", "Pichau needs a human check")]


def test_blocked_to_failing_clears_the_blocked_alert_and_raises_the_failing_one() -> None:
    health = FakeHealthSource(reading("pichau", "Pichau", "blocked", "human_check"))
    fixture = Fixture(health)
    fixture.reconcile()

    health.set(reading("pichau", "Pichau", "failing", "run_failed"))
    result = fixture.reconcile()

    assert result == ConnectorAlertsReconciled((AlertRef(FAILING, "pichau"),), (AlertRef(BLOCKED, "pichau"),))
    assert fixture.open_alerts() == [(FAILING, "pichau", "Connector stopped working: Pichau")]


def test_failing_blocked_failing_raises_the_failing_alert_twice() -> None:
    health = FakeHealthSource(reading("pichau", "Pichau", "failing", "run_failed"))
    fixture = Fixture(health)
    fixture.reconcile()
    health.set(reading("pichau", "Pichau", "blocked", "human_check"))
    fixture.reconcile()
    health.set(reading("pichau", "Pichau", "failing", "run_failed"))

    fixture.reconcile()

    assert sum(1 for a in fixture.all_alerts() if a.type is AlertType.CONNECTOR_FAILING) == 2


def test_a_source_that_goes_back_to_never_read_has_its_open_alert_cleared() -> None:
    health = FakeHealthSource(reading("pichau", "Pichau", "failing", "run_failed"))
    fixture = Fixture(health)
    fixture.reconcile()

    health.set(reading("pichau", "Pichau", None))
    result = fixture.reconcile()

    assert result == ConnectorAlertsReconciled((), (AlertRef(FAILING, "pichau"),))
    assert fixture.open_alerts() == []


def test_sources_are_independent() -> None:
    health = FakeHealthSource(
        reading("pichau", "Pichau", "failing", "no_results"), reading("kabum", "Kabum", "failing", "run_failed")
    )
    fixture = Fixture(health)
    fixture.reconcile()

    health.set(reading("pichau", "Pichau", "failing", "no_results"), reading("kabum", "Kabum", "healthy"))
    result = fixture.reconcile()

    assert result == ConnectorAlertsReconciled((), (AlertRef(FAILING, "kabum"),))
    assert fixture.open_alerts() == [(FAILING, "pichau", "Connector stopped working: Pichau")]


def test_a_source_removed_from_the_registry_keeps_its_open_alert() -> None:
    health = FakeHealthSource(reading("pichau", "Pichau", "failing", "run_failed"))
    fixture = Fixture(health)
    fixture.reconcile()

    health.set()
    fixture.reconcile()

    assert len(fixture.open_alerts()) == 1


def test_nothing_registered_reconciles_to_nothing() -> None:
    assert Fixture().reconcile() == ConnectorAlertsReconciled((), ())


def test_an_error_on_one_source_is_logged_and_the_others_are_still_reconciled(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class BrokenForPichau(InMemoryAlertRepository):
        def add_if_none_open(self, alert: Alert) -> bool:
            if alert.subject == "pichau":
                raise RuntimeError("locked")
            return super().add_if_none_open(alert)

    fixture = Fixture(
        FakeHealthSource(
            reading("pichau", "Pichau", "failing", "run_failed"), reading("kabum", "Kabum", "failing", "run_failed")
        ),
        BrokenForPichau(),
    )

    with caplog.at_level(logging.ERROR):
        result = fixture.reconcile()

    assert result == ConnectorAlertsReconciled((AlertRef(FAILING, "kabum"),), ())
    assert any("pichau" in record.getMessage() and record.exc_info for record in caplog.records)
