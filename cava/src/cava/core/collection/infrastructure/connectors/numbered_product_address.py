"""The `/produto/<number>/<slug>` addresses, for the sources that use them; the number identifies the product."""

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

_PRODUCT_PATH = re.compile(r"/produto/(?P<id>[0-9]+)(?:/[^/\s\ud800-\udfff]*)?/?")


@dataclass(frozen=True, slots=True)
class ProductAddress:
    host: str
    external_id: str
    url: str  # without query string and fragment


def product_address_of(url: str, base_url: str = "") -> ProductAddress | None:
    try:
        parts = urlsplit(urljoin(base_url, url.strip()))
    except ValueError:  # such as an unclosed "[" in the host
        return None
    path = _PRODUCT_PATH.fullmatch(parts.path)
    if path is None or parts.scheme not in ("http", "https"):
        return None
    return ProductAddress(parts.netloc.lower(), path["id"], f"{parts.scheme}://{parts.netloc}{parts.path}")


def is_another_product(href: str, address: ProductAddress) -> bool:
    target = product_address_of(href, address.url)
    return target is not None and target.external_id != address.external_id
