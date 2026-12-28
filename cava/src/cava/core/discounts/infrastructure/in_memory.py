from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime

from cava.core.discounts.application.ports.cashback_providers import CashbackProvider
from cava.core.discounts.application.ports.cashback_rule_repository import KnownProvider
from cava.core.discounts.domain.cashback_provider import CashbackProviderSwitch
from cava.core.discounts.domain.cashback_rule import CashbackRule, CashbackRuleId, provider_key


class InMemoryCashbackRuleRepository:
    """Rule versions and switches held in memory, for tests; `SqliteCashbackRuleRepository` is the real one."""

    def __init__(self) -> None:
        self._rules: list[CashbackRule] = []
        self._switches: dict[str, CashbackProviderSwitch] = {}
        self.switch_log: list[CashbackProviderSwitch] = []

    def current_for(self, sources: Collection[str]) -> tuple[CashbackRule, ...]:
        return tuple(rule for rule in self._sorted() if rule.is_current and rule.source in sources)

    def current_with_switches(self, sources: Collection[str]) -> tuple[tuple[CashbackRule, bool], ...]:
        return tuple((rule, self._is_enabled(rule)) for rule in self.current_for(sources))

    def current(self, source: str, provider: str) -> CashbackRule | None:
        return next(
            (
                rule
                for rule in self._rules
                if rule.is_current and rule.source == source and rule.provider_key == provider_key(provider)
            ),
            None,
        )

    def last_version(self, source: str, provider: str) -> int:
        return max(
            (
                rule.version
                for rule in self._rules
                if rule.source == source and rule.provider_key == provider_key(provider)
            ),
            default=0,
        )

    def all_for_listing(self, include_history: bool) -> tuple[CashbackRule, ...]:
        return tuple(rule for rule in self._sorted() if include_history or rule.is_current)

    def known_provider(self, provider: str) -> KnownProvider | None:
        first = next((rule for rule in self._rules if rule.provider_key == provider_key(provider)), None)
        return None if first is None else KnownProvider(first.provider, first.kind)

    def apply(self, ends: Sequence[tuple[CashbackRuleId, datetime]], additions: Sequence[CashbackRule]) -> None:
        for rule_id, at in ends:
            self._rules = [
                rule.ended(at) if rule.rule_id == rule_id and rule.is_current else rule for rule in self._rules
            ]
        self._rules.extend(additions)

    def switch_for(self, provider: str) -> CashbackProviderSwitch | None:
        return self._switches.get(provider_key(provider))

    def switches(self) -> tuple[CashbackProviderSwitch, ...]:
        return tuple(self._switches.values())

    def record_switch(self, switch: CashbackProviderSwitch) -> None:
        self._switches[switch.provider_key] = switch
        self.switch_log.append(switch)

    def _is_enabled(self, rule: CashbackRule) -> bool:
        switch = self._switches.get(rule.provider_key)
        return True if switch is None else switch.enabled

    def _sorted(self) -> list[CashbackRule]:
        return sorted(self._rules, key=lambda rule: (rule.source, rule.provider_key, rule.version))


class InMemoryCashbackProviders:
    """Portals served from memory, for tests."""

    def __init__(self, providers: Mapping[str, CashbackProvider]) -> None:
        self._providers = dict(providers)

    def names(self) -> tuple[str, ...]:
        return tuple(self._providers)

    @contextmanager
    def open(self, name: str) -> Iterator[CashbackProvider]:
        yield self._providers[name]


class FixedKnownSources:
    def __init__(self, names: Iterable[str]) -> None:
        self._names = tuple(names)

    def names(self) -> tuple[str, ...]:
        return self._names
