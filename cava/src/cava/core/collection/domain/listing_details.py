import re
from dataclasses import dataclass
from enum import StrEnum

from cava.core.collection.domain.source import SourceId

_WEB_ADDRESS = re.compile(r"https?://\S+", re.IGNORECASE)


class Condition(StrEnum):
    NEW = "new"
    USED = "used"
    REFURBISHED = "refurbished"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Seller:
    """Only what a source shows publicly about the business; no other seller data is kept (BR-COL-13).

    When the source itself sells, the external id is the source id.
    """

    external_id: str
    public_name: str
    reputation: str | None = None

    def __post_init__(self) -> None:
        if not self.external_id.strip():
            raise ValueError("a seller external id cannot be blank")
        if not self.public_name.strip():
            raise ValueError(f"seller {self.external_id} has a blank public name")


@dataclass(frozen=True, slots=True)
class ListingIdentifiers:
    """Product codes as the page shows them, not validated."""

    gtin: str | None = None
    brand: str | None = None
    model: str | None = None
    mpn: str | None = None

    def or_else(self, earlier: ListingIdentifiers) -> ListingIdentifiers:
        """Fills the codes missing here from an earlier observation: search results show fewer than product pages."""
        return ListingIdentifiers(
            gtin=self.gtin or earlier.gtin,
            brand=self.brand or earlier.brand,
            model=self.model or earlier.model,
            mpn=self.mpn or earlier.mpn,
        )


@dataclass(frozen=True, slots=True)
class ListingKey:
    """Each seller is its own order group, so the same page under another seller is another listing (BR-COL-11)."""

    source_id: SourceId
    seller_external_id: str
    external_id: str

    def __post_init__(self) -> None:
        if not self.seller_external_id.strip() or not self.external_id.strip():
            raise ValueError(f"a listing of {self.source_id.value} needs a seller and an external id")


def require_valid_listing_details(external_id: str, url: str, title: str, per_customer_limit: int | None) -> None:
    if not external_id.strip():
        raise ValueError("a listing external id cannot be blank")
    if _WEB_ADDRESS.fullmatch(url) is None:
        raise ValueError(f'listing {external_id} needs an http or https address, got "{url}"')
    if not title.strip():
        raise ValueError(f"listing {external_id} has a blank title")
    if per_customer_limit is not None and per_customer_limit < 0:
        raise ValueError(f"listing {external_id} has a negative per-customer limit {per_customer_limit}")
