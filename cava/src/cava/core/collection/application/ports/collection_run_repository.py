from typing import Protocol

from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId


class CollectionRunRepository(Protocol):
    def add(self, run: CollectionRun) -> None: ...

    def save(self, run: CollectionRun) -> None:
        """Stores the new state of a run already added."""
        ...

    def get(self, run_id: CollectionRunId) -> CollectionRun | None: ...
