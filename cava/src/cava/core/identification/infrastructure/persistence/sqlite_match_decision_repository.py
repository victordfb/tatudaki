from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, Row, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from cava.core.identification.application.ports.match_decision_repository import StoredMatchDecision
from cava.core.identification.domain.match_decision import (
    Conflict,
    Doubtful,
    Ignored,
    Linked,
    MatchBasis,
    MatchDecision,
    Unmatched,
)
from cava.core.identification.domain.product import ProductId
from cava.core.identification.infrastructure.persistence.tables import match_decisions
from cava.core.shared_kernel.stored_values import instant_to_text, text_to_instant


class SqliteMatchDecisionRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, listing_id: UUID) -> StoredMatchDecision | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(match_decisions).where(match_decisions.c.listing_id == str(listing_id))
            ).one_or_none()
            return None if row is None else StoredMatchDecision(_decision_from(row), text_to_instant(row.decided_at))

    def save(self, listing_id: UUID, decision: MatchDecision, decided_at: datetime) -> None:
        row = {
            "listing_id": str(listing_id),
            "decided_at": instant_to_text(decided_at),
            # Every column is written, so replacing a decision leaves nothing of the earlier one.
            "basis": None,
            "product_id": None,
            "gtin_product_id": None,
            "mpn_product_id": None,
            **_decision_columns_of(decision),
        }
        with self._engine.begin() as connection:
            connection.execute(
                sqlite_insert(match_decisions)
                .values(row)
                .on_conflict_do_update(index_elements=[match_decisions.c.listing_id], set_=row)
            )


def _decision_columns_of(decision: MatchDecision) -> dict[str, str]:
    match decision:
        case Linked(product_id, basis):
            return {"outcome": "linked", "basis": basis.value, "product_id": str(product_id.value)}
        case Conflict(gtin_product, mpn_product):
            return {
                "outcome": "conflict",
                "gtin_product_id": str(gtin_product.value),
                "mpn_product_id": str(mpn_product.value),
            }
        case Unmatched():
            return {"outcome": "unmatched"}
        case Doubtful():
            return {"outcome": "doubtful"}
        case Ignored():
            return {"outcome": "ignored"}


def _decision_from(row: Row[Any]) -> MatchDecision:
    match row.outcome:
        case "linked":
            return Linked(ProductId(UUID(row.product_id)), MatchBasis(row.basis))
        case "conflict":
            return Conflict(ProductId(UUID(row.gtin_product_id)), ProductId(UUID(row.mpn_product_id)))
        case "unmatched":
            return Unmatched()
        case "doubtful":
            return Doubtful()
        case "ignored":
            return Ignored()
        case outcome:
            raise ValueError(f'unknown match outcome "{outcome}"')
