from cava.core.discounts.application.ports.cashback_rule_repository import CashbackRuleRepository
from cava.core.discounts.domain.cashback_rule import CashbackRule as StoredCashbackRule
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule


class DiscountsCashbackCatalog:
    """Cashback rules from the Discounts context's current versions; with `CollectedOfferCatalog`, the planning
    modules that know another context. Planning drops the disabled and expired ones."""

    def __init__(self, rules: CashbackRuleRepository) -> None:
        self._rules = rules

    def cashback_rules_for(self, sources: frozenset[str]) -> tuple[CashbackRule, ...]:
        return tuple(_planning_rule_of(rule, enabled) for rule, enabled in self._rules.current_with_switches(sources))


def _planning_rule_of(rule: StoredCashbackRule, provider_enabled: bool) -> CashbackRule:
    return CashbackRule(
        source=rule.source,
        provider=rule.provider,
        kind=CashbackKind(rule.kind.value),
        percent=rule.percent,
        cap=rule.cap,
        minimum=rule.minimum,
        valid_until=rule.valid_until,
        void_with_outside_coupons=rule.void_with_outside_coupons,
        provider_enabled=provider_enabled,
    )
