from cava.core.collection.application.ports.source_connectors import SourceConnectors


class RegisteredSourceNames:
    """The names that offers carry: those of the sources that Cava collects from."""

    def __init__(self, source_connectors: SourceConnectors) -> None:
        self._source_connectors = source_connectors

    def names(self) -> tuple[str, ...]:
        return tuple(source.name for source in self._source_connectors.sources())
