from typing import Protocol


class CoverageSources(Protocol):
    def names(self) -> tuple[str, ...]:
        """The names of the registered sources, in registration order; the names that offers carry."""
        ...
