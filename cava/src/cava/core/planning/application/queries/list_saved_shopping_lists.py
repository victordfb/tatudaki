from dataclasses import dataclass
from typing import Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Query


@dataclass(frozen=True, slots=True)
class SavedShoppingListView:
    shopping_list_id: UUID
    name: str
    product_ids: tuple[str, ...]  # every product the list's lines and useful extras accept


@dataclass(frozen=True, slots=True)
class ListSavedShoppingLists(Query[tuple[SavedShoppingListView, ...], Never]):
    """The lists a schedule keeps re-optimizing: purchase lists, the newest of each name, newest first."""
