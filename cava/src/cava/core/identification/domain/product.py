import uuid
from dataclasses import dataclass, field

from cava.core.identification.domain.product_identifiers import ProductIdentifiers


@dataclass(frozen=True, slots=True)
class ProductId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> ProductId:
        return cls(uuid.uuid7())


@dataclass(frozen=True, slots=True)
class Product:
    """Anything that can be bought. It has no condition: new and used listings share their product (BR-IDN-10)."""

    product_id: ProductId
    name: str
    identifiers: ProductIdentifiers = field(default_factory=ProductIdentifiers)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError(f"product {self.product_id.value} has a blank name")
