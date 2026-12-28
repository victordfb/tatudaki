from collections.abc import Mapping, Set
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Connection, Engine, Row, Select, func, insert, or_, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from cava.core.collection.domain.collection_run import CollectionRunId
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, ListingKey, Seller
from cava.core.collection.domain.price_point import PricePoint
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.persistence.tables import listings, price_snapshots, sellers
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_instant_to_text,
    optional_money_to_text,
    text_to_instant,
    text_to_optional_instant,
    text_to_optional_money,
)


class SqliteListingRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def find(self, key: ListingKey) -> Listing | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                _listings_with_sellers().where(
                    listings.c.source_id == key.source_id.value,
                    listings.c.seller_external_id == key.seller_external_id,
                    listings.c.external_id == key.external_id,
                )
            ).one_or_none()
            return None if row is None else _listing_from(row)

    def get(self, listing_id: ListingId) -> Listing | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                _listings_with_sellers().where(listings.c.id == str(listing_id.value))
            ).one_or_none()
            return None if row is None else _listing_from(row)

    def open_listings(self) -> tuple[Listing, ...]:
        return self._open_listings_where()

    def open_listings_of(self, source_id: SourceId) -> tuple[Listing, ...]:
        return self._open_listings_where(listings.c.source_id == source_id.value)

    def open_listings_linked_to(self, product_ids: Set[str]) -> tuple[Listing, ...]:
        return self._open_listings_where(listings.c.product_id.in_(product_ids))

    def record(self, listing: Listing, snapshot: PriceSnapshot) -> None:
        if snapshot.listing_id != listing.listing_id:
            raise ValueError(f"the snapshot belongs to listing {snapshot.listing_id.value}")
        seller_row = _seller_row_of(listing)
        with self._engine.begin() as connection:
            connection.execute(
                sqlite_insert(sellers)
                .values(seller_row)
                .on_conflict_do_update(index_elements=[sellers.c.source_id, sellers.c.external_id], set_=seller_row)
            )
            _upsert_listing(connection, listing)
            connection.execute(insert(price_snapshots).values(_snapshot_row_of(snapshot)))

    def save(self, listing: Listing) -> None:
        with self._engine.begin() as connection:
            connection.execute(sqlite_insert(sellers).values(_seller_row_of(listing)).on_conflict_do_nothing())
            _upsert_listing(connection, listing)

    def snapshots_of(self, listing_id: ListingId) -> tuple[PriceSnapshot, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(price_snapshots)
                .where(price_snapshots.c.listing_id == str(listing_id.value))
                .order_by(price_snapshots.c.seen_at, price_snapshots.c.run_id)
            )
            return tuple(_snapshot_from(row) for row in rows)

    def last_valid_snapshot_of(self, listing_id: ListingId) -> PriceSnapshot | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(price_snapshots)
                .where(
                    price_snapshots.c.listing_id == str(listing_id.value),
                    price_snapshots.c.suspect.is_(False),
                    or_(price_snapshots.c.card_price.is_not(None), price_snapshots.c.pix_price.is_not(None)),
                )
                .order_by(price_snapshots.c.seen_at.desc(), price_snapshots.c.run_id.desc())
                .limit(1)
            ).one_or_none()
            return None if row is None else _snapshot_from(row)

    def newest_trusted_snapshots_of(self, listing_ids: Set[ListingId]) -> Mapping[ListingId, PriceSnapshot]:
        recency = func.row_number().over(
            partition_by=price_snapshots.c.listing_id,
            order_by=(price_snapshots.c.seen_at.desc(), price_snapshots.c.run_id.desc()),
        )
        trusted = (
            select(price_snapshots, recency.label("recency"))
            .where(
                price_snapshots.c.listing_id.in_([str(listing_id.value) for listing_id in listing_ids]),
                price_snapshots.c.suspect.is_(False),
            )
            .subquery()
        )
        with self._engine.connect() as connection:
            snapshots = [
                _snapshot_from(row) for row in connection.execute(select(trusted).where(trusted.c.recency == 1))
            ]
        return {snapshot.listing_id: snapshot for snapshot in snapshots}

    def price_points_linked_to(
        self, product_ids: Set[str], since: datetime, before: datetime
    ) -> tuple[PricePoint, ...]:
        if not product_ids:
            return ()
        query = (
            select(
                listings.c.product_id,
                listings.c.source_id,
                price_snapshots.c.card_price,
                price_snapshots.c.pix_price,
                price_snapshots.c.seen_at,
            )
            .join_from(price_snapshots, listings, price_snapshots.c.listing_id == listings.c.id)
            .where(
                listings.c.product_id.in_(sorted(product_ids)),
                listings.c.condition == Condition.NEW.value,
                price_snapshots.c.suspect.is_(False),
                or_(price_snapshots.c.card_price.is_not(None), price_snapshots.c.pix_price.is_not(None)),
                or_(price_snapshots.c.stock.is_(None), price_snapshots.c.stock > 0),
                price_snapshots.c.seen_at >= instant_to_text(since),
                price_snapshots.c.seen_at < instant_to_text(before),
            )
        )
        with self._engine.connect() as connection:
            rows = connection.execute(query).all()
        points = [
            PricePoint(
                product_id=row.product_id,
                source_id=SourceId(row.source_id),
                seen_at=text_to_instant(row.seen_at),
                price=min(price for price in _prices_of(row.card_price, row.pix_price)),
            )
            for row in rows
        ]
        return tuple(sorted(points, key=lambda point: (point.seen_at, point.product_id, point.source_id.value)))

    def _open_listings_where(self, *criteria: ColumnElement[bool]) -> tuple[Listing, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                _listings_with_sellers()
                .where(listings.c.closed_at.is_(None), *criteria)
                .order_by(listings.c.id)  # uuid7 ids sort by creation time
            )
            return tuple(_listing_from(row) for row in rows)


def _prices_of(card_price: str | None, pix_price: str | None) -> list[Money]:
    return [money for money in (text_to_optional_money(card_price), text_to_optional_money(pix_price)) if money]


def _listings_with_sellers() -> Select[Any]:
    return select(listings, sellers.c.public_name, sellers.c.reputation).join_from(listings, sellers)


def _upsert_listing(connection: Connection, listing: Listing) -> None:
    row = _listing_row_of(listing)
    connection.execute(
        sqlite_insert(listings).values(row).on_conflict_do_update(index_elements=[listings.c.id], set_=row)
    )


def _seller_row_of(listing: Listing) -> dict[str, Any]:
    return {
        "source_id": listing.source_id.value,
        "external_id": listing.seller.external_id,
        "public_name": listing.seller.public_name,
        "reputation": listing.seller.reputation,
    }


def _listing_row_of(listing: Listing) -> dict[str, Any]:
    return {
        "id": str(listing.listing_id.value),
        "source_id": listing.source_id.value,
        "seller_external_id": listing.seller.external_id,
        "external_id": listing.external_id,
        "url": listing.url,
        "title": listing.title,
        "condition": listing.condition.value,
        "per_customer_limit": listing.per_customer_limit,
        "gtin": listing.identifiers.gtin,
        "brand": listing.identifiers.brand,
        "model": listing.identifiers.model,
        "mpn": listing.identifiers.mpn,
        "product_id": listing.product_id,
        "closed_at": optional_instant_to_text(listing.closed_at),
    }


def _snapshot_row_of(snapshot: PriceSnapshot) -> dict[str, Any]:
    return {
        "listing_id": str(snapshot.listing_id.value),
        "run_id": str(snapshot.run_id.value),
        "card_price": optional_money_to_text(snapshot.card_price),
        "pix_price": optional_money_to_text(snapshot.pix_price),
        "stock": snapshot.stock,
        "seen_at": instant_to_text(snapshot.seen_at),
        "suspect": snapshot.suspect,
    }


def _listing_from(row: Row[Any]) -> Listing:
    return Listing(
        listing_id=ListingId(UUID(row.id)),
        source_id=SourceId(row.source_id),
        external_id=row.external_id,
        seller=Seller(row.seller_external_id, row.public_name, row.reputation),
        url=row.url,
        title=row.title,
        condition=Condition(row.condition),
        per_customer_limit=row.per_customer_limit,
        identifiers=ListingIdentifiers(gtin=row.gtin, brand=row.brand, model=row.model, mpn=row.mpn),
        product_id=row.product_id,
        closed_at=text_to_optional_instant(row.closed_at),
    )


def _snapshot_from(row: Row[Any]) -> PriceSnapshot:
    return PriceSnapshot(
        listing_id=ListingId(UUID(row.listing_id)),
        run_id=CollectionRunId(UUID(row.run_id)),
        card_price=text_to_optional_money(row.card_price),
        pix_price=text_to_optional_money(row.pix_price),
        stock=row.stock,
        seen_at=text_to_instant(row.seen_at),
        suspect=row.suspect,
    )
