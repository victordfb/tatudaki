from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from cava.core.shared_kernel.messaging import Command
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives and Money only, never discounts-domain types.


@dataclass(frozen=True, slots=True)
class InvalidCashbackRule:
    reason: str

    @property
    def message(self) -> str:
        return self.reason


@dataclass(frozen=True, slots=True)
class UnknownCashbackSource:
    source: str

    @property
    def message(self) -> str:
        return f"{self.source} is not a known source"


@dataclass(frozen=True, slots=True)
class ProviderKindConflict:
    provider: str
    existing_kind: Literal["portal", "source_program"]

    @property
    def message(self) -> str:
        return f"{self.provider} already has {self.existing_kind} rules"


@dataclass(frozen=True, slots=True)
class RuleAdded:
    version: int


@dataclass(frozen=True, slots=True)
class RuleChanged:
    """The terms differ from the current version, which was closed; this is the new one."""

    version: int


@dataclass(frozen=True, slots=True)
class RuleUnchanged:
    version: int


type AddCashbackRuleOutcome = RuleAdded | RuleChanged | RuleUnchanged
type AddCashbackRuleError = InvalidCashbackRule | UnknownCashbackSource | ProviderKindConflict


@dataclass(frozen=True, slots=True)
class AddCashbackRule(Command[AddCashbackRuleOutcome, AddCashbackRuleError]):
    """Types in one provider's rate at one source; same terms as the current version change nothing."""

    source: str
    provider: str
    kind: Literal["portal", "source_program"]
    percent: Decimal
    cap: Money | None = None
    minimum: Money | None = None
    valid_until: date | None = None  # the last valid day, inclusive
    void_with_outside_coupons: bool = False
