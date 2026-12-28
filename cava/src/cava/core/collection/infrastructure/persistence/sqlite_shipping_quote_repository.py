import uuid

from sqlalchemy import Engine, select

from cava.core.collection.domain.shipping import Cep
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.persistence.tables import shipping_quotes
from cava.core.shared_kernel.stored_values import instant_to_text, money_to_text, text_to_instant, text_to_money


class SqliteShippingQuoteRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, quote: StoredShippingQuote) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                shipping_quotes.insert().values(
                    quote_id=str(uuid.uuid7()),
                    source_id=quote.source_id.value,
                    cep=quote.cep.digits,
                    basket=quote.basket.text,
                    fee=money_to_text(quote.fee),
                    delivery_business_days=quote.delivery_business_days,
                    quoted_at=instant_to_text(quote.quoted_at),
                )
            )

    def newest_for(self, source_id: SourceId, cep: Cep, basket: BasketKey) -> StoredShippingQuote | None:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(shipping_quotes).where(
                    shipping_quotes.c.source_id == source_id.value,
                    shipping_quotes.c.cep == cep.digits,
                    shipping_quotes.c.basket == basket.text,
                )
            ).all()
        quotes = [
            StoredShippingQuote(
                source_id=source_id,
                cep=cep,
                basket=basket,
                fee=text_to_money(row.fee),
                delivery_business_days=row.delivery_business_days,
                quoted_at=text_to_instant(row.quoted_at),
            )
            for row in rows
        ]
        return max(quotes, key=lambda quote: quote.quoted_at, default=None)
