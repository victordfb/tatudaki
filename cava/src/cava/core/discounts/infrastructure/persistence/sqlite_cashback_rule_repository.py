from collections.abc import Collection, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, func, insert, select, update

from cava.core.discounts.application.ports.cashback_rule_repository import KnownProvider
from cava.core.discounts.domain.cashback_provider import CashbackProviderSwitch
from cava.core.discounts.domain.cashback_rule import (
    CashbackKind,
    CashbackOrigin,
    CashbackRule,
    CashbackRuleId,
    provider_key,
)
from cava.core.discounts.infrastructure.persistence.cashback_tables import (
    cashback_provider_changes,
    cashback_providers,
    cashback_rules,
)
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    optional_instant_to_text,
    optional_money_to_text,
    text_to_instant,
    text_to_optional_instant,
    text_to_optional_money,
)

_ORDER = (cashback_rules.c.source, cashback_rules.c.provider_key, cashback_rules.c.version)


class SqliteCashbackRuleRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def current_for(self, sources: Collection[str]) -> tuple[CashbackRule, ...]:
        with self._engine.connect() as connection:
            return _current_of(connection, sources)

    def current_with_switches(self, sources: Collection[str]) -> tuple[tuple[CashbackRule, bool], ...]:
        with self._engine.connect() as connection:  # one read: a plan never sees half of a write
            rules = _current_of(connection, sources)
            disabled = set(
                connection.scalars(select(cashback_providers.c.provider_key).where(cashback_providers.c.enabled == 0))
            )
        return tuple((rule, rule.provider_key not in disabled) for rule in rules)

    def current(self, source: str, provider: str) -> CashbackRule | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(cashback_rules).where(
                    cashback_rules.c.source == source,
                    cashback_rules.c.provider_key == provider_key(provider),
                    cashback_rules.c.ended_at.is_(None),
                )
            ).first()
        return None if row is None else _rule_from(row)

    def last_version(self, source: str, provider: str) -> int:
        with self._engine.connect() as connection:
            highest = connection.scalar(
                select(func.max(cashback_rules.c.version)).where(
                    cashback_rules.c.source == source, cashback_rules.c.provider_key == provider_key(provider)
                )
            )
        return 0 if highest is None else int(highest)

    def all_for_listing(self, include_history: bool) -> tuple[CashbackRule, ...]:
        query = select(cashback_rules).order_by(*_ORDER)
        if not include_history:
            query = query.where(cashback_rules.c.ended_at.is_(None))
        with self._engine.connect() as connection:
            return tuple(_rule_from(row) for row in connection.execute(query))

    def known_provider(self, provider: str) -> KnownProvider | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(cashback_rules.c.provider, cashback_rules.c.kind)
                .where(cashback_rules.c.provider_key == provider_key(provider))
                .order_by(cashback_rules.c.created_at, cashback_rules.c.id)
                .limit(1)
            ).first()
        return None if row is None else KnownProvider(row.provider, CashbackKind(row.kind))

    def apply(self, ends: Sequence[tuple[CashbackRuleId, datetime]], additions: Sequence[CashbackRule]) -> None:
        with self._engine.begin() as connection:
            for rule_id, at in ends:
                connection.execute(
                    update(cashback_rules)
                    .where(cashback_rules.c.id == str(rule_id.value), cashback_rules.c.ended_at.is_(None))
                    .values(ended_at=instant_to_text(at))
                )
            if additions:
                connection.execute(insert(cashback_rules), [_row_of(rule) for rule in additions])

    def switch_for(self, provider: str) -> CashbackProviderSwitch | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                select(cashback_providers).where(cashback_providers.c.provider_key == provider_key(provider))
            ).first()
        return None if row is None else _switch_from(row)

    def switches(self) -> tuple[CashbackProviderSwitch, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(select(cashback_providers).order_by(cashback_providers.c.provider_key))
            return tuple(_switch_from(row) for row in rows)

    def record_switch(self, switch: CashbackProviderSwitch) -> None:
        values = {
            "provider": switch.canonical_provider,
            "enabled": int(switch.enabled),
            "changed_at": instant_to_text(switch.changed_at),
        }
        with self._engine.begin() as connection:
            updated = connection.execute(
                update(cashback_providers)
                .where(cashback_providers.c.provider_key == switch.provider_key)
                .values(values)
            )
            if updated.rowcount == 0:
                connection.execute(insert(cashback_providers).values(provider_key=switch.provider_key, **values))
            connection.execute(
                insert(cashback_provider_changes).values(
                    provider_key=switch.provider_key, enabled=values["enabled"], changed_at=values["changed_at"]
                )
            )


def _current_of(connection: Connection, sources: Collection[str]) -> tuple[CashbackRule, ...]:
    rows = connection.execute(
        select(cashback_rules)
        .where(cashback_rules.c.source.in_(list(sources)), cashback_rules.c.ended_at.is_(None))
        .order_by(*_ORDER)
    )
    return tuple(_rule_from(row) for row in rows)


def _row_of(rule: CashbackRule) -> dict[str, Any]:
    return {
        "id": str(rule.rule_id.value),
        "source": rule.source,
        "provider": rule.provider,
        "provider_key": rule.provider_key,
        "kind": rule.kind.value,
        "percent": str(rule.percent),
        "cap": optional_money_to_text(rule.cap),
        "minimum": optional_money_to_text(rule.minimum),
        "valid_until": optional_instant_to_text(rule.valid_until),
        "void_with_outside_coupons": int(rule.void_with_outside_coupons),
        "origin": rule.origin.value,
        "version": rule.version,
        "created_at": instant_to_text(rule.created_at),
        "ended_at": optional_instant_to_text(rule.ended_at),
    }


def _rule_from(row: Row[Any]) -> CashbackRule:
    return CashbackRule(
        rule_id=CashbackRuleId(UUID(row.id)),
        source=row.source,
        provider=row.provider,
        kind=CashbackKind(row.kind),
        percent=Decimal(row.percent),
        origin=CashbackOrigin(row.origin),
        version=row.version,
        created_at=text_to_instant(row.created_at),
        cap=text_to_optional_money(row.cap),
        minimum=text_to_optional_money(row.minimum),
        valid_until=text_to_optional_instant(row.valid_until),
        void_with_outside_coupons=bool(row.void_with_outside_coupons),
        ended_at=text_to_optional_instant(row.ended_at),
    )


def _switch_from(row: Row[Any]) -> CashbackProviderSwitch:
    return CashbackProviderSwitch(row.provider, bool(row.enabled), text_to_instant(row.changed_at))
