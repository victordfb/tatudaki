from collections.abc import Iterable

from cava.core.planning.domain.shopping_list import ShoppingList
from cava.core.planning.domain.values import PlanningMode


def saved_lists_of(newest_first: Iterable[ShoppingList]) -> tuple[ShoppingList, ...]:
    """Purchase lists only (quote lists are answered once), and of each name (trimmed, any letter case) the newest."""
    newest_by_name: dict[str, ShoppingList] = {}
    for shopping_list in newest_first:
        if shopping_list.mode is PlanningMode.PURCHASE:
            newest_by_name.setdefault(shopping_list.name.strip().casefold(), shopping_list)
    return tuple(newest_by_name.values())
