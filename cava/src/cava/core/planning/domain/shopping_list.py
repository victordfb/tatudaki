import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from cava.core.planning.domain.offer import Offer
from cava.core.planning.domain.values import Condition, PlanningMode, ProductId, Quantity
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class ShoppingListId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> ShoppingListId:
        return cls(uuid.uuid7())


@dataclass(frozen=True, slots=True)
class Line:
    line_number: int
    label: str
    quantity: Quantity
    accepted_products: tuple[ProductId, ...]
    used_allowed: bool
    refs: tuple[str, ...]  # opaque to Cava, echoed unchanged on every planned item

    def __post_init__(self) -> None:
        if self.line_number < 1:
            raise ValueError(f"a line number must be at least 1, got {self.line_number}")
        if not self.label.strip():
            raise ValueError(f"line {self.line_number}: the label is blank")
        if not self.accepted_products:
            raise ValueError(f"line {self.line_number}: no accepted products")
        if len(set(self.accepted_products)) != len(self.accepted_products):
            raise ValueError(f"line {self.line_number}: a product is listed twice")

    def accepts(self, offer: Offer) -> bool:
        return offer.product_id in self.accepted_products and (offer.condition is Condition.NEW or self.used_allowed)


@dataclass(frozen=True, slots=True)
class LineDraft:
    """Unvalidated line input; ShoppingList.create turns drafts into Lines."""

    label: str
    quantity: int
    accepted_products: tuple[str, ...]
    used_allowed: bool
    refs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ShoppingListRejected:
    problems: tuple[str, ...]

    @property
    def message(self) -> str:
        return "; ".join(self.problems)


@dataclass(frozen=True, slots=True)
class ShoppingList:
    shopping_list_id: ShoppingListId
    name: str
    mode: PlanningMode
    lines: tuple[Line, ...]
    created_at: datetime

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("the shopping list name is blank")
        if not self.lines:
            raise ValueError("the shopping list has no lines")
        if [line.line_number for line in self.lines] != list(range(1, len(self.lines) + 1)):
            raise ValueError("shopping list lines must be numbered 1..n in order")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError(f"the shopping list was created at a naive datetime {self.created_at.isoformat()}")

    @classmethod
    def create(
        cls,
        shopping_list_id: ShoppingListId,
        name: str,
        mode: PlanningMode,
        lines: Sequence[LineDraft],
        created_at: datetime,
    ) -> Result[ShoppingList, ShoppingListRejected]:
        problems: list[str] = []
        if not name.strip():
            problems.append("the shopping list name is blank")
        if not lines:
            problems.append("the shopping list has no lines")
        for line_number, draft in enumerate(lines, start=1):
            problems.extend(_problems_of(line_number, draft))
        if problems:
            return Err(ShoppingListRejected(tuple(problems)))
        return Ok(
            cls(
                shopping_list_id=shopping_list_id,
                name=name,
                mode=mode,
                lines=tuple(_line_from(line_number, draft) for line_number, draft in enumerate(lines, start=1)),
                created_at=created_at,
            )
        )

    def product_ids(self) -> frozenset[ProductId]:
        return frozenset(product_id for line in self.lines for product_id in line.accepted_products)

    def line(self, line_number: int) -> Line:
        for line in self.lines:
            if line.line_number == line_number:
                return line
        raise KeyError(line_number)


def _problems_of(line_number: int, draft: LineDraft) -> list[str]:
    problems: list[str] = []
    if not draft.label.strip():
        problems.append(f"line {line_number}: the label is blank")
    if draft.quantity < 1:
        problems.append(f"line {line_number}: quantity must be at least 1, got {draft.quantity}")
    if not draft.accepted_products:
        problems.append(f"line {line_number}: no accepted products")
    if any(not product.strip() for product in draft.accepted_products):
        problems.append(f"line {line_number}: blank product id")
    seen_products: set[str] = set()
    reported_duplicates: set[str] = set()
    for product in draft.accepted_products:
        if product in seen_products and product.strip() and product not in reported_duplicates:
            problems.append(f"line {line_number}: product {product} is listed twice")
            reported_duplicates.add(product)
        seen_products.add(product)
    return problems


def _line_from(line_number: int, draft: LineDraft) -> Line:
    return Line(
        line_number=line_number,
        label=draft.label,
        quantity=Quantity(draft.quantity),
        accepted_products=tuple(ProductId(product) for product in draft.accepted_products),
        used_allowed=draft.used_allowed,
        refs=draft.refs,
    )
