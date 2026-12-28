from typing import Never

from cava.core.discounts.application.ports.cashback_rule_repository import CashbackRuleRepository
from cava.core.discounts.application.queries.list_cashback_rules import CashbackRuleView, ListCashbackRules
from cava.core.discounts.domain.cashback_rule import CashbackRule
from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.result import Ok, Result


class ListCashbackRulesHandler:
    def __init__(self, rules: CashbackRuleRepository) -> None:
        self._rules = rules

    def handle(self, request: ListCashbackRules) -> Result[tuple[CashbackRuleView, ...], Never]:
        listed = self._rules.all_for_listing(request.include_history)
        disabled = {switch.provider_key for switch in self._rules.switches() if not switch.enabled}
        return Ok(tuple(_view_of(rule, rule.provider_key not in disabled) for rule in listed))


def _view_of(rule: CashbackRule, provider_enabled: bool) -> CashbackRuleView:
    return CashbackRuleView(
        rule_id=rule.rule_id.value,
        source=rule.source,
        provider=rule.provider,
        kind=rule.kind.value,
        percent=rule.percent,
        cap=rule.cap,
        minimum=rule.minimum,
        valid_until=None if rule.valid_until is None else in_business_time_zone(rule.valid_until).date(),
        void_with_outside_coupons=rule.void_with_outside_coupons,
        origin=rule.origin.value,
        version=rule.version,
        created_at=in_business_time_zone(rule.created_at),
        ended_at=None if rule.ended_at is None else in_business_time_zone(rule.ended_at),
        provider_enabled=provider_enabled,
    )
