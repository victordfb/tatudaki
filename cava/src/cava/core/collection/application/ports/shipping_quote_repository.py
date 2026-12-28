from typing import Protocol

from cava.core.collection.domain.shipping import Cep
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import SourceId


class ShippingQuoteRepository(Protocol):
    def add(self, quote: StoredShippingQuote) -> None:
        """Quotes are only added, never changed: the history stays for accuracy checks (Q48 D14)."""
        ...

    def newest_for(self, source_id: SourceId, cep: Cep, basket: BasketKey) -> StoredShippingQuote | None:
        """The latest quote of exactly this source, CEP and basket, valid or not."""
        ...
