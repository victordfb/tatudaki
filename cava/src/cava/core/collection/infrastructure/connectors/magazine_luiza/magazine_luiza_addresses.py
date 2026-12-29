"""The product addresses of Magazine Luiza: the code in `/p/<code>` identifies the product."""

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

HOST = "www.magazineluiza.com.br"
_HOSTS = frozenset({HOST, "magazineluiza.com.br"})
_PRODUCT_PATH = re.compile(
    r"(?:/[^/\s\ud800-\udfff]+)?/p/(?P<code>[a-z0-9]{6,14})(?:/[^\s\ud800-\udfff]*)?", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class ProductAddress:
    code: str
    url: str  # always `https://www.magazineluiza.com.br/p/<code>/`, the code in lower case


def product_address_of(url: str, base_url: str = "") -> ProductAddress | None:
    try:
        parts = urlsplit(urljoin(base_url, url.strip()))
        host = (parts.hostname or "").lower()
    except ValueError:  # such as an unclosed "[" in the host
        return None
    path = _PRODUCT_PATH.fullmatch(parts.path)
    if path is None or parts.scheme not in ("http", "https") or host not in _HOSTS:
        return None
    code = path["code"].lower()
    return ProductAddress(code, f"https://{HOST}/p/{code}/")


def is_another_product(href: str, address: ProductAddress) -> bool:
    target = product_address_of(href, address.url)
    return target is not None and target.code != address.code
