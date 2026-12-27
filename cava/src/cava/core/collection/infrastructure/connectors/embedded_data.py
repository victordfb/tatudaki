"""Safe reading of the JSON that comes with a page: missing, damaged or mistyped data is None, never an exception."""

import json
import re
from decimal import Decimal, InvalidOperation

from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument
from cava.core.shared_kernel.money import Money

_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")  # half an emoji in the JSON: cannot be encoded, so not stored
_PRICE_CEILING = Decimal(1_000_000_000)  # far above any product: a larger number is damaged data


def parse_json(text: str | None) -> object:
    """None for anything that is not valid JSON; numbers with decimals are exact."""
    if text is None:
        return None
    try:
        content: object = json.loads(text, parse_float=Decimal, parse_constant=lambda _: None)
    except ValueError, InvalidOperation, RecursionError:
        return None
    return content


def value_at(data: object, *path: str) -> object:
    """The value under these keys, or None when one is missing or its parent is not an object."""
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def text_of(value: object) -> str | None:
    """None also for damaged text, so that it is handled like a missing value."""
    if not isinstance(value, str) or _LONE_SURROGATE.search(value):
        return None
    return " ".join(value.split()) or None


def identifier_of(value: object) -> str | None:
    """Ids come as numbers or as text."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return text_of(value)


def price_of(value: object) -> Money | None:
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        return None
    amount = Decimal(value)
    if not 0 < amount < _PRICE_CEILING:
        return None
    price = Money.rounded_half_up(amount)
    return price if price.is_positive() else None


def schema_term_of(value: object) -> str | None:
    """`newcondition` for "https://schema.org/NewCondition", with or without the address."""
    text = text_of(value)
    return None if text is None else text.rstrip("/").rpartition("/")[2].lower()


def structured_product_of(document: HtmlDocument) -> object:
    """The first JSON-LD `Product`, or None; a damaged block does not hide the others."""
    for script in document.scripts_of_type("application/ld+json"):
        content = parse_json(script)
        for entry in content if isinstance(content, list) else [content]:
            graph = value_at(entry, "@graph")
            for candidate in [entry, *(graph if isinstance(graph, list) else [])]:
                types = value_at(candidate, "@type")
                if types == "Product" or (isinstance(types, list) and "Product" in types):
                    return candidate
    return None


def first_offer_of(structured: object) -> object:
    offers = value_at(structured, "offers")
    if isinstance(offers, list):
        return offers[0] if offers else None
    return offers
