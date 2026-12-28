from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Query
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives and Money only, never discounts-domain types.


@dataclass(frozen=True, slots=True)
class CashbackRuleView:
    rule_id: UUID
    source: str
    provider: str
    kind: Literal["portal", "source_program"]
    percent: Decimal
    cap: Money | None
    minimum: Money | None
    valid_until: date | None  # the last valid day
    void_with_outside_coupons: bool
    origin: Literal["manual", "portal"]
    version: int
    created_at: datetime  # aware, America/Sao_Paulo
    ended_at: datetime | None  # None: the current version
    provider_enabled: bool


@dataclass(frozen=True, slots=True)
class ListCashbackRules(Query[tuple[CashbackRuleView, ...], Never]):
    """Current versions, by source then provider; with `include_history`, the ended ones too, oldest version first."""

    include_history: bool = False
