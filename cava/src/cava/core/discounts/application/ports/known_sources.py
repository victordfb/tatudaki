from typing import Protocol


class KnownSources(Protocol):
    def names(self) -> tuple[str, ...]:
        """The names of the sources Cava collects from."""
        ...
