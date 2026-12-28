from dataclasses import dataclass
from typing import Protocol

from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import BrandedMpn, BrandModel, Gtin
from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class CodeAlreadyTaken:
    code: Gtin | BrandedMpn
    owner: ProductId

    @property
    def message(self) -> str:
        match self.code:
            case Gtin(value):
                code = f"GTIN {value}"
            case BrandedMpn(brand, mpn):
                code = f"MPN {brand.text} {mpn.text}"
        return f"{code} already belongs to product {self.owner.value}"


class ProductRepository(Protocol):
    """Each GTIN, and each MPN of a brand, belongs to one product at most (BR-IDN-3)."""

    def add(self, product: Product) -> Result[None, CodeAlreadyTaken]:
        """Stores the whole product, or nothing when one of its codes has an owner."""
        ...

    def get(self, product_id: ProductId) -> Product | None: ...

    def find_by_gtin(self, gtin: Gtin) -> Product | None: ...

    def find_by_mpn(self, mpn: BrandedMpn) -> Product | None: ...

    def find_by_model(self, model: BrandModel) -> tuple[Product, ...]:
        """Every product with this brand and model, oldest first: unlike a code, they may name several."""
        ...
