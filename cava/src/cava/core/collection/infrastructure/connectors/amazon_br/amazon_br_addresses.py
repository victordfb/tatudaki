"""The product addresses of Amazon BR: the ASIN in `/dp/<ASIN>` or `/gp/product/<ASIN>` identifies the product."""

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

HOST = "www.amazon.com.br"
_HOSTS = frozenset({HOST, "amazon.com.br"})
_PRODUCT_PATH = re.compile(
    r"(?:/[^/\s\ud800-\udfff]+)?/(?:dp|gp/product)/(?P<asin>[A-Z0-9]{10})(?:/[^\s\ud800-\udfff]*)?"
)


@dataclass(frozen=True, slots=True)
class ProductAddress:
    asin: str
    url: str  # always `https://www.amazon.com.br/dp/<ASIN>`


def product_address_of(url: str, base_url: str = "") -> ProductAddress | None:
    try:
        parts = urlsplit(urljoin(base_url, url.strip()))
        host = (parts.hostname or "").lower()
    except ValueError:  # such as an unclosed "[" in the host
        return None
    path = _PRODUCT_PATH.fullmatch(parts.path)
    if path is None or parts.scheme not in ("http", "https") or host not in _HOSTS:
        return None
    return ProductAddress(path["asin"], f"https://{HOST}/dp/{path['asin']}")


def is_another_product(href: str, address: ProductAddress) -> bool:
    target = product_address_of(href, address.url)
    return target is not None and target.asin != address.asin
