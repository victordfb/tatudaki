from collections.abc import Iterable
from uuid import UUID


def distinct_ids(product_ids: Iterable[UUID]) -> tuple[UUID, ...]:
    return tuple(dict.fromkeys(product_ids))


def distinct_texts(texts: Iterable[str]) -> tuple[str, ...]:
    """One text per spelling that differs by more than case and outer blanks; the first spelling and the order stay."""
    by_key: dict[str, str] = {}
    for text in texts:
        if text.strip():
            by_key.setdefault(text.strip().casefold(), text.strip())
    return tuple(by_key.values())
