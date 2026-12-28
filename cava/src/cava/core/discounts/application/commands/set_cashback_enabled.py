from dataclasses import dataclass

from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class UnknownCashbackProvider:
    provider: str

    @property
    def message(self) -> str:
        return f"{self.provider} has no cashback rule"


@dataclass(frozen=True, slots=True)
class CashbackSwitched:
    provider: str  # canonical spelling
    enabled: bool
    changed: bool  # False: it already was so and nothing was written


@dataclass(frozen=True, slots=True)
class SetCashbackEnabled(Command[CashbackSwitched, UnknownCashbackProvider]):
    """Switches a provider on or off for every source; rules and versions stay (BR-DSC-11)."""

    provider: str
    enabled: bool
