"""The addresses of Mercado Livre. Catalog products and items share the id format `MLB123`, hence the two types."""

import re
from dataclasses import dataclass
from typing import NewType
from urllib.parse import SplitResult, urljoin, urlsplit

CatalogId = NewType("CatalogId", str)
ItemId = NewType("ItemId", str)

_SITE = "MLB"
_CATALOG_PATH = re.compile(r"(?:/[^/\s\ud800-\udfff]+)?/p/(?P<id>MLB[0-9]{1,20})(?P<sellers>/s)?/?")
_ITEM_PATH = re.compile(r"/MLB-(?P<digits>[0-9]{1,20})-(?:[^/\s\ud800-\udfff]*-)?_JM/?")


@dataclass(frozen=True, slots=True)
class CatalogAddress:
    """A product of the catalog, which many sellers may offer."""

    origin: str
    catalog_id: CatalogId
    url: str  # without query string and fragment

    def sellers_url(self, page: int = 1) -> str:
        first_page = f"{self.origin}/p/{self.catalog_id}/s"
        return first_page if page == 1 else f"{first_page}?page={page}"

    def offer_url(self, item_id: ItemId) -> str:
        """Opens the product with this seller's offer, and still leads back to the product."""
        return f"{self.origin}/p/{self.catalog_id}?pdp_filters=item_id:{item_id}"


@dataclass(frozen=True, slots=True)
class ItemAddress:
    """A page of one seller's item."""

    origin: str
    item_id: ItemId
    url: str  # without query string and fragment


def catalog_address_of(url: str, base_url: str = "") -> CatalogAddress | None:
    return _catalog_address(url, base_url, is_sellers_page=False)


def sellers_address_of(url: str) -> CatalogAddress | None:
    """The product whose sellers this page lists."""
    return _catalog_address(url, "", is_sellers_page=True)


def item_address_of(url: str, base_url: str = "") -> ItemAddress | None:
    parts = _web_address(url, base_url)
    path = None if parts is None else _ITEM_PATH.fullmatch(parts.path)
    if parts is None or path is None:
        return None
    origin = _origin_of(parts)
    return ItemAddress(origin, ItemId(f"{_SITE}{path['digits']}"), f"{origin}{parts.path}")


def host_of(url: str) -> str | None:
    parts = _web_address(url, "")
    return None if parts is None else parts.netloc.lower()


def _catalog_address(url: str, base_url: str, *, is_sellers_page: bool) -> CatalogAddress | None:
    parts = _web_address(url, base_url)
    path = None if parts is None else _CATALOG_PATH.fullmatch(parts.path)
    if parts is None or path is None or (path["sellers"] is not None) != is_sellers_page:
        return None
    origin = _origin_of(parts)
    return CatalogAddress(origin, CatalogId(path["id"]), f"{origin}{parts.path}")


def _web_address(url: str, base_url: str) -> SplitResult | None:
    try:
        parts = urlsplit(urljoin(base_url, url.strip()))
    except ValueError:  # such as an unclosed "[" in the host
        return None
    return parts if parts.scheme in ("http", "https") else None


def _origin_of(parts: SplitResult) -> str:
    return f"{parts.scheme}://{parts.netloc.lower()}"
