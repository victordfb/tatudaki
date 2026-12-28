from typing import Protocol
from uuid import UUID

from cava.core.watchlists.domain.list_reference import ListReference


class ListReferenceRepository(Protocol):
    def get(self, shopping_list_id: UUID) -> ListReference | None: ...

    def save(self, reference: ListReference) -> None:
        """Adds the reference or replaces the list's one."""
        ...

    def list_all(self) -> tuple[ListReference, ...]: ...
