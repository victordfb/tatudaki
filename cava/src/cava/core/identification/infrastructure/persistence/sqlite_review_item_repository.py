from collections.abc import Set
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, Select, delete, insert, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.application.ports.review_item_repository import ReviewItemAlreadyClosedError
from cava.core.identification.domain.match_decision import MatchBasis
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import Gtin
from cava.core.identification.domain.review_item import (
    AnswerKind,
    JudgedCodes,
    ReviewAnswer,
    ReviewCandidate,
    ReviewItem,
    ReviewItemId,
    ReviewStatus,
)
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import insert_product
from cava.core.identification.infrastructure.persistence.tables import review_item_candidates, review_items
from cava.core.shared_kernel.result import Err, Ok, Result
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_instant_to_text,
    text_to_instant,
    text_to_optional_instant,
)


class SqliteReviewItemRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, item_id: ReviewItemId) -> ReviewItem | None:
        return self._first(select(review_items).where(review_items.c.id == str(item_id.value)))

    def open_item_of(self, listing_id: UUID) -> ReviewItem | None:
        return self._first(
            select(review_items).where(
                review_items.c.listing_id == str(listing_id), review_items.c.status == ReviewStatus.OPEN.value
            )
        )

    def latest_answered_of(self, listing_id: UUID) -> ReviewItem | None:
        return self._first(
            select(review_items)
            .where(review_items.c.listing_id == str(listing_id), review_items.c.status == ReviewStatus.ANSWERED.value)
            .order_by(review_items.c.closed_at.desc(), review_items.c.id.desc())
            .limit(1)
        )

    def open_items(self) -> tuple[ReviewItem, ...]:
        return self._all(
            select(review_items)
            .where(review_items.c.status == ReviewStatus.OPEN.value)
            .order_by(review_items.c.opened_at, review_items.c.id)
        )

    def save(self, item: ReviewItem) -> None:
        with self._engine.begin() as connection:
            _write(connection, item)

    def save_answer(self, item: ReviewItem, new_product: Product | None = None) -> Result[None, CodeAlreadyTaken]:
        with self._engine.begin() as connection:
            if new_product is not None:
                added = insert_product(connection, new_product)
                if isinstance(added, Err):
                    return added
            _write(connection, item)
            return Ok(None)

    def listings_awaiting_review_over(self, product_ids: Set[ProductId]) -> frozenset[UUID]:
        ids = [str(product_id.value) for product_id in product_ids]
        with self._engine.connect() as connection:
            listing_ids = connection.scalars(
                select(review_items.c.listing_id)
                .join(review_item_candidates, review_item_candidates.c.item_id == review_items.c.id)
                .where(review_items.c.status == ReviewStatus.OPEN.value, review_item_candidates.c.product_id.in_(ids))
            )
            return frozenset(UUID(listing_id) for listing_id in listing_ids)

    def _first(self, query: Select[Any]) -> ReviewItem | None:
        return next(iter(self._all(query)), None)

    def _all(self, query: Select[Any]) -> tuple[ReviewItem, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(query).all()
            return tuple(_item_from(row, _candidates_of(connection, row.id)) for row in rows)


def _write(connection: Connection, item: ReviewItem) -> None:
    row = _row_of(item)
    written_id = connection.scalar(
        sqlite_insert(review_items)
        .values(row)
        .on_conflict_do_update(
            index_elements=[review_items.c.id], set_=row, where=review_items.c.status == ReviewStatus.OPEN.value
        )
        .returning(review_items.c.id)
    )
    if written_id is None:
        raise ReviewItemAlreadyClosedError(item.item_id)
    connection.execute(delete(review_item_candidates).where(review_item_candidates.c.item_id == row["id"]))
    candidate_rows = [
        {
            "item_id": row["id"],
            "product_id": str(candidate.product_id.value),
            "position": position,
            "reason": candidate.reason.value,
            "similarity": candidate.similarity,
        }
        for position, candidate in enumerate(item.candidates)
    ]
    if candidate_rows:  # SQLAlchemy rejects an executemany without parameters
        connection.execute(insert(review_item_candidates), candidate_rows)


def _row_of(item: ReviewItem) -> dict[str, Any]:
    answer = item.answer
    answer_product = None if answer is None else answer.product_id
    return {
        "id": str(item.item_id.value),
        "listing_id": str(item.listing_id),
        "status": item.status.value,
        "opened_at": instant_to_text(item.opened_at),
        "gtin": None if item.codes.gtin is None else item.codes.gtin.value,
        "mpn_key": item.codes.mpn_key,
        "closed_at": optional_instant_to_text(item.closed_at),
        "answer": None if answer is None else answer.kind.value,
        "answer_product_id": None if answer_product is None else str(answer_product.value),
    }


def _candidates_of(connection: Connection, item_id: str) -> tuple[ReviewCandidate, ...]:
    rows = connection.execute(
        select(review_item_candidates)
        .where(review_item_candidates.c.item_id == item_id)
        .order_by(review_item_candidates.c.position)
    )
    return tuple(
        ReviewCandidate(ProductId(UUID(row.product_id)), MatchBasis(row.reason), row.similarity) for row in rows
    )


def _item_from(row: Row[Any], candidates: tuple[ReviewCandidate, ...]) -> ReviewItem:
    answer_product = None if row.answer_product_id is None else ProductId(UUID(row.answer_product_id))
    return ReviewItem(
        item_id=ReviewItemId(UUID(row.id)),
        listing_id=UUID(row.listing_id),
        codes=JudgedCodes(None if row.gtin is None else Gtin(row.gtin), row.mpn_key),
        candidates=candidates,
        opened_at=text_to_instant(row.opened_at),
        status=ReviewStatus(row.status),
        closed_at=text_to_optional_instant(row.closed_at),
        answer=None if row.answer is None else ReviewAnswer(AnswerKind(row.answer), answer_product),
    )
