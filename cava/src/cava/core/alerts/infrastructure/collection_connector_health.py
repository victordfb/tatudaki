from cava.core.alerts.application.ports.connector_health_source import ConnectorHealthReading
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok


class CollectionConnectorHealth:
    """Reads each source's stored health through collection's query; it takes the mediator so it can be built first."""

    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def current(self) -> tuple[ConnectorHealthReading, ...]:
        match self._mediator.send(ListSourcesHealth()):
            case Ok(views):
                return tuple(ConnectorHealthReading(v.source, v.name, v.health, v.reason, v.since) for v in views)
            case Err(error):
                raise RuntimeError(f"cannot read the sources' health: {error.message}")
