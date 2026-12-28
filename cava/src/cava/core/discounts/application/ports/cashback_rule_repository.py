from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from cava.core.discounts.domain.cashback_provider import CashbackProviderSwitch
from cava.core.discounts.domain.cashback_rule import CashbackKind, CashbackRule, CashbackRuleId


@dataclass(frozen=True, slots=True)
class KnownProvider:
    """A provider that has a rule: its canonical (first entered) spelling and its one kind."""

    name: str
    kind: CashbackKind


class CashbackRuleRepository(Protocol):
    """Rule versions are only added or ended; there is no delete (BR-DSC-14)."""

    def current_for(self, sources: Collection[str]) -> tuple[CashbackRule, ...]:
        """The current (not ended) versions of those sources, by source then provider."""
        ...

    def current_with_switches(self, sources: Collection[str]) -> tuple[tuple[CashbackRule, bool], ...]:
        """Each current version of those sources with its provider's switch, read together."""
        ...

    def current(self, source: str, provider: str) -> CashbackRule | None: ...

    def last_version(self, source: str, provider: str) -> int:
        """The highest version ever stored for the pair, 0 when there is none."""
        ...

    def all_for_listing(self, include_history: bool) -> tuple[CashbackRule, ...]:
        """By source, provider, then version; ended versions only with `include_history`."""
        ...

    def known_provider(self, provider: str) -> KnownProvider | None: ...

    def apply(self, ends: Sequence[tuple[CashbackRuleId, datetime]], additions: Sequence[CashbackRule]) -> None:
        """Ends and adds versions in one transaction."""
        ...

    def switch_for(self, provider: str) -> CashbackProviderSwitch | None: ...

    def switches(self) -> tuple[CashbackProviderSwitch, ...]: ...

    def record_switch(self, switch: CashbackProviderSwitch) -> None:
        """Sets the provider's switch and appends the change to its log, in one transaction."""
        ...
