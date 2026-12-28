from dataclasses import dataclass
from datetime import datetime

from cava.core.discounts.application.ports.cashback_rule_repository import CashbackRuleRepository
from cava.core.discounts.domain.cashback_rule import CashbackRule, CashbackRuleId


@dataclass(frozen=True, slots=True)
class VersionWrite:
    ends: tuple[tuple[CashbackRuleId, datetime], ...]
    additions: tuple[CashbackRule, ...]


def supersede(current: CashbackRule | None, new: CashbackRule, now: datetime) -> VersionWrite:
    """Closes the current version, if any, and opens the new one (BR-DSC-14)."""
    ends = () if current is None else ((current.rule_id, now),)
    return VersionWrite(ends, (new,))


def write(repository: CashbackRuleRepository, *writes: VersionWrite) -> None:
    repository.apply(
        tuple(end for each in writes for end in each.ends),
        tuple(addition for each in writes for addition in each.additions),
    )
