from dataclasses import dataclass
from datetime import datetime

from cava.core.discounts.domain.cashback_rule import canonical_provider, provider_key


@dataclass(frozen=True, slots=True)
class CashbackProviderSwitch:
    """A provider's on/off switch, covering all its sources (BR-DSC-11); a provider without one is on."""

    provider: str
    enabled: bool
    changed_at: datetime

    def __post_init__(self) -> None:
        if not self.provider.strip():
            raise ValueError("a cashback provider switch needs a provider")
        if self.changed_at.tzinfo is None or self.changed_at.utcoffset() is None:
            raise ValueError("changed_at is a naive datetime")

    @property
    def provider_key(self) -> str:
        return provider_key(self.provider)

    @property
    def canonical_provider(self) -> str:
        return canonical_provider(self.provider)
