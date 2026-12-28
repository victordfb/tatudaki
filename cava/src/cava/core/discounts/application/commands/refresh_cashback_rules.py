import re
from dataclasses import dataclass

from cava.core.shared_kernel.messaging import Command

_MAX_DETAIL_LENGTH = 500


@dataclass(frozen=True, slots=True)
class UnknownCashbackPortal:
    provider: str

    @property
    def message(self) -> str:
        return f"{self.provider} is not a cashback portal Cava can read"


@dataclass(frozen=True, slots=True)
class CashbackProviderFailed:
    """The portal could not be read or understood; nothing was changed. The detail holds no page content."""

    kind: str
    detail: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "detail", re.sub(r"\s+", " ", self.detail).strip()[:_MAX_DETAIL_LENGTH])

    @property
    def message(self) -> str:
        return f"the portal could not be read ({self.kind}): {self.detail}"


@dataclass(frozen=True, slots=True)
class CashbackRefreshSummary:
    added: int
    changed: int
    unchanged: int
    ended: int
    skipped_manual: int
    ignored_stores: int
    unreadable: int


type RefreshCashbackRulesError = UnknownCashbackPortal | CashbackProviderFailed


@dataclass(frozen=True, slots=True)
class RefreshCashbackRules(Command[CashbackRefreshSummary, RefreshCashbackRulesError]):
    """Reads a cashback portal and stores its rates as portal-origin rules; a manual rule is never replaced."""

    provider: str
