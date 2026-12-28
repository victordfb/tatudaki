import uuid
from collections.abc import Sequence, Set
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from cava.core.planning.domain.offer import Offer
from cava.core.planning.domain.values import PlanningMode, ProductId, Quantity
from cava.core.shared_kernel.result import Err, Ok, Result

DEFAULT_EXTRA_UNITS_CAP = 1


@dataclass(frozen=True, slots=True)
class ShoppingListId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> ShoppingListId:
        return cls(uuid.uuid7())


class LineRejection(StrEnum):
    """Why the identifiers of a line name no product to buy (BR-IDN-11)."""

    IDENTIFIER_CONFLICT = "identifier_conflict"
    NO_USABLE_IDENTIFIER = "no_usable_identifier"
    AMBIGUOUS_MODEL = "ambiguous_model"


@dataclass(frozen=True, slots=True)
class Line:
    line_number: int
    label: str
    quantity: Quantity
    accepted_products: tuple[ProductId, ...]
    used_allowed: bool
    refs: tuple[str, ...]  # opaque to Cava, echoed unchanged on every planned item
    extra_units_cap: int = DEFAULT_EXTRA_UNITS_CAP  # units beyond the quantity, over all its offers (BR-BP-19)
    rejection: LineRejection | None = None  # set: the line has no accepted products and is never bought

    def __post_init__(self) -> None:
        if self.line_number < 1:
            raise ValueError(f"a line number must be at least 1, got {self.line_number}")
        if not self.label.strip():
            raise ValueError(f"line {self.line_number}: the label is blank")
        if not self.accepted_products and self.rejection is None:
            raise ValueError(f"line {self.line_number}: no accepted products")
        if self.accepted_products and self.rejection is not None:
            raise ValueError(f"line {self.line_number}: a rejected line has no accepted products")
        if len(set(self.accepted_products)) != len(self.accepted_products):
            raise ValueError(f"line {self.line_number}: a product is listed twice")
        if self.extra_units_cap < 0:
            raise ValueError(
                f"line {self.line_number}: the extra units cap must be at least 0, got {self.extra_units_cap}"
            )

    def accepts(self, offer: Offer) -> bool:
        return offer.product_id in self.accepted_products and (self.used_allowed or not offer.condition.counts_as_used)


@dataclass(frozen=True, slots=True)
class LineDraft:
    """Unvalidated line input; ShoppingList.create turns drafts into Lines."""

    label: str
    quantity: int
    accepted_products: tuple[str, ...]
    used_allowed: bool
    refs: tuple[str, ...]
    extra_units_cap: int = DEFAULT_EXTRA_UNITS_CAP
    rejection: LineRejection | None = None


@dataclass(frozen=True, slots=True)
class UsefulExtra:
    """An optional item nobody ordered: at most one new unit, bought only when it lowers the real total (BR-BP-19)."""

    label: str
    accepted_products: tuple[ProductId, ...]

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise ValueError("a useful extra has a blank label")
        if not self.accepted_products:
            raise ValueError(f"useful extra {self.label}: no accepted products")
        if len(set(self.accepted_products)) != len(self.accepted_products):
            raise ValueError(f"useful extra {self.label}: a product is listed twice")

    def accepts(self, offer: Offer) -> bool:
        return offer.product_id in self.accepted_products and not offer.condition.counts_as_used


@dataclass(frozen=True, slots=True)
class UsefulExtraDraft:
    """Unvalidated useful-extra input; ShoppingList.create turns drafts into UsefulExtras."""

    label: str
    accepted_products: tuple[str, ...]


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
    useful_extras: tuple[UsefulExtra, ...] = ()
    deadline: date | None = None  # the last day the parts may reach the workshop; None: whenever (BR-BP-20)

    def __post_init__(self) -> None:
        if isinstance(self.deadline, datetime):  # a datetime is also a date
            raise TypeError(f"the shopping list deadline is a calendar date, got a datetime {self.deadline}")
        if not self.name.strip():
            raise ValueError("the shopping list name is blank")
        if not self.lines:
            raise ValueError("the shopping list has no lines")
        if [line.line_number for line in self.lines] != list(range(1, len(self.lines) + 1)):
            raise ValueError("shopping list lines must be numbered 1..n in order")
        extra_products = [product for extra in self.useful_extras for product in extra.accepted_products]
        if len(set(extra_products)) != len(extra_products):
            raise ValueError("a product is in two useful extras")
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
        useful_extras: Sequence[UsefulExtraDraft] = (),
        deadline: date | None = None,
    ) -> Result[ShoppingList, ShoppingListRejected]:
        problems = shopping_list_problems(name, lines, useful_extras)
        if problems:
            return Err(ShoppingListRejected(problems))
        return Ok(
            cls(
                shopping_list_id=shopping_list_id,
                name=name,
                mode=mode,
                lines=tuple(_line_from(line_number, draft) for line_number, draft in enumerate(lines, start=1)),
                created_at=created_at,
                useful_extras=tuple(
                    UsefulExtra(extra.label, tuple(ProductId(product) for product in extra.accepted_products))
                    for extra in useful_extras
                ),
                deadline=deadline,
            )
        )

    def product_ids(self) -> frozenset[ProductId]:
        """Every product worth fetching offers for: the lines' and the useful extras'."""
        line_products = {product_id for line in self.lines for product_id in line.accepted_products}
        extra_products = {product_id for extra in self.useful_extras for product_id in extra.accepted_products}
        return frozenset(line_products | extra_products)

    def line(self, line_number: int) -> Line:
        for line in self.lines:
            if line.line_number == line_number:
                return line
        raise KeyError(line_number)


def shopping_list_problems(
    name: str,
    lines: Sequence[LineDraft],
    useful_extras: Sequence[UsefulExtraDraft] = (),
    unresolved_lines: Set[int] = frozenset(),
) -> tuple[str, ...]:
    """Everything wrong with a requested list. Unresolved lines are the numbers of those given by identifiers, whose
    products are not known yet, so a request can be checked before any product is created for it."""
    problems: list[str] = []
    if not name.strip():
        problems.append("the shopping list name is blank")
    if not lines:
        problems.append("the shopping list has no lines")
    for line_number, draft in enumerate(lines, start=1):
        problems.extend(_problems_of(line_number, draft, is_unresolved=line_number in unresolved_lines))
    problems.extend(_useful_extra_problems(useful_extras))
    return tuple(problems)


def _problems_of(line_number: int, draft: LineDraft, *, is_unresolved: bool) -> list[str]:
    where = f"line {line_number}"
    problems: list[str] = []
    if not draft.label.strip():
        problems.append(f"{where}: the label is blank")
    if draft.quantity < 1:
        problems.append(f"{where}: quantity must be at least 1, got {draft.quantity}")
    if is_unresolved:
        if draft.accepted_products:
            problems.append(f"{where}: accepted products and accepted items cannot be given together")
    elif draft.rejection is None:
        problems.extend(_accepted_products_problems(where, draft.accepted_products))
    if draft.extra_units_cap < 0:
        problems.append(f"{where}: the extra units cap must be at least 0, got {draft.extra_units_cap}")
    return problems


def _useful_extra_problems(drafts: Sequence[UsefulExtraDraft]) -> list[str]:
    problems: list[str] = []
    extra_number_by_product: dict[str, int] = {}
    for extra_number, draft in enumerate(drafts, start=1):
        where = f"useful extra {extra_number}"
        if not draft.label.strip():
            problems.append(f"{where}: the label is blank")
        problems.extend(_accepted_products_problems(where, draft.accepted_products))
        for product in dict.fromkeys(draft.accepted_products):
            first_number = extra_number_by_product.setdefault(product, extra_number)
            if first_number != extra_number and product.strip():
                problems.append(f"{where}: product {product} is already in useful extra {first_number}")
    return problems


def _accepted_products_problems(where: str, accepted_products: tuple[str, ...]) -> list[str]:
    problems: list[str] = []
    if not accepted_products:
        problems.append(f"{where}: no accepted products")
    if any(not product.strip() for product in accepted_products):
        problems.append(f"{where}: blank product id")
    seen_products: set[str] = set()
    reported_duplicates: set[str] = set()
    for product in accepted_products:
        if product in seen_products and product.strip() and product not in reported_duplicates:
            problems.append(f"{where}: product {product} is listed twice")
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
        extra_units_cap=draft.extra_units_cap,
        rejection=draft.rejection,
    )
