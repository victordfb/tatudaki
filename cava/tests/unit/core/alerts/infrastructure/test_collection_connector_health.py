from datetime import datetime

import pytest

from cava.core.alerts.application.ports.connector_health_source import ConnectorHealthReading
from cava.core.alerts.infrastructure.collection_connector_health import CollectionConnectorHealth
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth, SourceHealthView
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from tests.alerts_world import NOW


def view(source: str, name: str, health: str | None, reason: str | None, since: datetime | None) -> SourceHealthView:
    return SourceHealthView(source, name, health, reason, "detail", health == "failing", since, since, 1, None, None)


class FakeMediator:
    def __init__(self, answer: object) -> None:
        self.answer = answer
        self.sent: list[object] = []

    def send(self, request: object) -> object:
        self.sent.append(request)
        return self.answer


def test_every_source_health_view_becomes_a_reading_in_order() -> None:
    mediator = FakeMediator(
        Ok(
            (
                view("kabum", "Kabum", "healthy", None, NOW),
                view("pichau", "Pichau", "failing", "no_results", NOW),
                view("mercado-livre", "Mercado Livre", None, None, None),
            )
        )
    )

    readings = CollectionConnectorHealth(mediator).current()  # type: ignore[arg-type]

    assert mediator.sent == [ListSourcesHealth()]
    assert readings == (
        ConnectorHealthReading("kabum", "Kabum", "healthy", None, NOW),
        ConnectorHealthReading("pichau", "Pichau", "failing", "no_results", NOW),
        ConnectorHealthReading("mercado-livre", "Mercado Livre", None, None, None),
    )


def test_no_sources_gives_no_readings() -> None:
    assert CollectionConnectorHealth(FakeMediator(Ok(()))).current() == ()  # type: ignore[arg-type]


def test_an_error_answer_is_raised_so_the_listener_guard_logs_it() -> None:
    class Rejected:
        message = "nope"

    with pytest.raises(RuntimeError, match="nope"):
        CollectionConnectorHealth(FakeMediator(Err(Rejected()))).current()  # type: ignore[arg-type]


def test_the_adapter_takes_the_mediator_port() -> None:
    mediator: Mediator = FakeMediator(Ok(()))  # type: ignore[assignment]

    assert CollectionConnectorHealth(mediator).current() == ()
