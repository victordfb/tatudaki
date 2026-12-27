from dataclasses import dataclass
from enum import StrEnum


@dataclass(frozen=True, slots=True, order=True)
class ProductId:
    value: str

    def __post_init__(self) -> None:
        if not self.value.strip():
            raise ValueError("a product id cannot be blank")


@dataclass(frozen=True, slots=True, order=True)
class Quantity:
    units: int

    def __post_init__(self) -> None:
        if isinstance(self.units, bool) or not isinstance(self.units, int):
            raise TypeError(f"a quantity needs an int, got {type(self.units).__name__}")
        if self.units < 1:
            raise ValueError(f"a quantity must be at least 1, got {self.units}")


@dataclass(frozen=True, slots=True)
class OrderGroup:
    """The unit that pays shipping once per placed order: a source, or one seller inside a marketplace."""

    source: str
    seller: str | None = None  # None: the source sells the item itself

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("an order group source cannot be blank")
        if self.seller is not None and not self.seller.strip():
            raise ValueError("an order group seller cannot be blank; use None when the source sells the item")

    @property
    def display_name(self) -> str:
        return self.source if self.seller is None else f"{self.source} \u00b7 {self.seller}"

    @property
    def sort_key(self) -> tuple[str, str]:
        return (self.source, self.seller or "")


class Condition(StrEnum):
    NEW = "new"
    USED = "used"
    REFURBISHED = "refurbished"
    UNKNOWN = "unknown"

    @property
    def counts_as_used(self) -> bool:
        """Everything not known to be new is treated as used (BR-COL-12)."""
        return self is not Condition.NEW


class PaymentMethod(StrEnum):
    PIX = "pix"
    CARD = "card"


class PlanningMode(StrEnum):
    PURCHASE = "purchase"
    QUOTE = "quote"
