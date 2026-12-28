from dataclasses import dataclass

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class Quoted:
    quote: ShippingQuote
    from_store: bool  # True: a stored quote that is still valid, so the source was not asked


@dataclass(frozen=True, slots=True)
class NotDelivered:
    """The source does not deliver this basket to the CEP."""


@dataclass(frozen=True, slots=True)
class Failed:
    failure: ConnectorFailure


type QuoteOutcome = Quoted | NotDelivered | Failed


@dataclass(frozen=True, slots=True)
class UnknownQuoteSource:
    source_id: SourceId

    @property
    def message(self) -> str:
        return f"{self.source_id.value} is not a registered source"


@dataclass(frozen=True, slots=True)
class QuoteBasketShipping(Command[QuoteOutcome, UnknownQuoteSource]):
    """A valid stored quote for the source, CEP and basket, otherwise the source's calculator (BR-COL-14, BR-COL-15)."""

    source_id: SourceId
    cep: Cep
    basket: tuple[BasketItem, ...]
