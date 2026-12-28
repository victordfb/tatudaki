from dataclasses import dataclass

from cava.core.planning.application.commands.create_buy_plan import ShoppingListLine
from cava.core.shared_kernel.messaging import Query


@dataclass(frozen=True, slots=True)
class ShoppingListRead:
    lines: tuple[ShoppingListLine, ...]  # ready for CreateBuyPlan


@dataclass(frozen=True, slots=True)
class UnreadableShoppingList:
    problems: tuple[str, ...]  # every one, with the number of its row in the text

    @property
    def message(self) -> str:
        return "unreadable shopping list: " + "; ".join(self.problems)


@dataclass(frozen=True, slots=True)
class ReadShoppingList(Query[ShoppingListRead, UnreadableShoppingList]):
    """Reads `qty; EAN; MPN; brand; model; alternatives; used_allowed` rows; it looks up and creates nothing."""

    content: str | bytes  # pasted text, or the bytes of a file
