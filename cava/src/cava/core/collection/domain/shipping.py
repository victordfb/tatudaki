import re
from dataclasses import dataclass

from cava.core.collection.domain.listing_details import ListingKey
from cava.core.shared_kernel.money import Money

_CEP = re.compile(r"[0-9]{8}")


@dataclass(frozen=True, slots=True)
class Cep:
    digits: str

    def __post_init__(self) -> None:
        if _CEP.fullmatch(self.digits) is None:
            raise ValueError(f'a CEP has exactly 8 digits, got "{self.digits}"')


@dataclass(frozen=True, slots=True)
class BasketItem:
    listing_key: ListingKey
    quantity: int

    def __post_init__(self) -> None:
        if self.quantity < 1:
            raise ValueError(f"a basket item quantity must be at least 1, got {self.quantity}")


@dataclass(frozen=True, slots=True)
class ShippingQuote:
    fee: Money
    delivery_business_days: int | None  # None: the source shows no estimate

    def __post_init__(self) -> None:
        if self.fee.is_negative():
            raise ValueError(f"a shipping fee cannot be negative, got {self.fee}")
        if self.delivery_business_days is not None and self.delivery_business_days < 0:
            raise ValueError(f"a delivery estimate cannot be negative, got {self.delivery_business_days}")
