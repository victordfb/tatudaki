"""Helpers shared by the alerts tests."""

from collections.abc import Mapping
from datetime import datetime

from cava.core.alerts.application.commands.raise_alert import PayloadValue, RaiseAlert
from cava.core.alerts.application.ports.connector_health_source import ConnectorHealthReading
from cava.core.alerts.domain.alert import Alert, AlertType
from cava.core.shared_kernel.result import Ok
from tests.monitoring_world import sao_paulo

NOW = sao_paulo(28, 9)
LATER = sao_paulo(28, 12)


def an_alert(
    subject: str = "pichau",
    alert_type: AlertType = AlertType.CONNECTOR_FAILING,
    title: str = "Connector stopped working: Pichau",
    payload: Mapping[str, PayloadValue] | None = None,
    now: datetime = NOW,
) -> Alert:
    result = Alert.raised(alert_type, subject, title, payload or {}, now)
    assert isinstance(result, Ok), result
    return result.value


def a_raise(
    subject: str = "pichau",
    alert_type: str = "connector_failing",
    title: str = "Connector stopped working: Pichau",
) -> RaiseAlert:
    return RaiseAlert(alert_type, subject, title, {"source": subject})


class FakeHealthSource:
    def __init__(self, *readings: ConnectorHealthReading) -> None:
        self.readings = readings
        self.reads = 0

    def set(self, *readings: ConnectorHealthReading) -> None:
        self.readings = readings

    def current(self) -> tuple[ConnectorHealthReading, ...]:
        self.reads += 1
        return self.readings


def reading(source: str, name: str, health: str | None, reason: str | None = None) -> ConnectorHealthReading:
    return ConnectorHealthReading(source, name, health, reason, NOW if health is not None else None)
