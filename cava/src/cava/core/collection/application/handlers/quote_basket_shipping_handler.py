from collections.abc import Sequence

from cava.core.collection.application.commands.quote_basket_shipping import (
    Failed,
    NotDelivered,
    QuoteBasketShipping,
    Quoted,
    QuoteOutcome,
    UnknownQuoteSource,
)
from cava.core.collection.application.ports.shipping_quote_repository import ShippingQuoteRepository
from cava.core.collection.application.ports.source_connectors import SourceConnectors
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class QuoteBasketShippingHandler:
    def __init__(self, connectors: SourceConnectors, quotes: ShippingQuoteRepository, clock: Clock) -> None:
        self._connectors = connectors
        self._quotes = quotes
        self._clock = clock

    def handle(self, request: QuoteBasketShipping) -> Result[QuoteOutcome, UnknownQuoteSource]:
        if request.source_id not in {source.source_id for source in self._connectors.sources()}:
            return Err(UnknownQuoteSource(request.source_id))
        return Ok(self.quote_baskets(request.source_id, request.cep, [request.basket])[0])

    def quote_baskets(
        self, source_id: SourceId, cep: Cep, baskets: Sequence[tuple[BasketItem, ...]]
    ) -> tuple[QuoteOutcome, ...]:
        """One outcome per basket. The source is opened once, and only when a basket has no valid stored quote.

        After the first failure the source is not asked again for the rest: its other baskets fail the same way.
        An exception from the connector ends the call, as for collection.
        """
        now = self._clock.now()
        outcomes: list[QuoteOutcome | None] = [None] * len(baskets)
        for position, basket in enumerate(baskets):
            if not basket:
                outcomes[position] = Failed(ConnectorFailure(FailureKind.UNEXPECTED, "a basket has no items"))
                continue
            stored = self._quotes.newest_for(source_id, cep, BasketKey.of(basket))
            if stored is not None and stored.is_valid_at(now):
                outcomes[position] = Quoted(stored.quote, from_store=True)
        missing = [position for position, outcome in enumerate(outcomes) if outcome is None]
        if missing:
            self._ask_source(source_id, cep, baskets, missing, outcomes)
        return tuple(outcome for outcome in outcomes if outcome is not None)

    def _ask_source(
        self,
        source_id: SourceId,
        cep: Cep,
        baskets: Sequence[tuple[BasketItem, ...]],
        positions: list[int],
        outcomes: list[QuoteOutcome | None],
    ) -> None:
        failure: ConnectorFailure | None = None
        with self._connectors.open(source_id) as connector:
            for position in positions:
                if failure is not None:
                    outcomes[position] = Failed(failure)
                    continue
                answer = connector.shipping_quote(baskets[position], cep)
                if isinstance(answer, Err):
                    failure = answer.error
                    outcomes[position] = Failed(failure)
                elif answer.value is None:
                    outcomes[position] = NotDelivered()
                else:
                    quote = answer.value
                    key = BasketKey.of(baskets[position])
                    stored = StoredShippingQuote(
                        source_id, cep, key, quote.fee, quote.delivery_business_days, self._clock.now()
                    )
                    self._quotes.add(stored)
                    outcomes[position] = Quoted(quote, from_store=False)
