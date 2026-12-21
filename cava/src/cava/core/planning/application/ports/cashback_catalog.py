from typing import Protocol

from cava.core.planning.domain.cashback import CashbackRule


class CashbackCatalog(Protocol):
    def cashback_rules_for(self, sources: frozenset[str]) -> tuple[CashbackRule, ...]: ...
