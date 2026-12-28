from cava.core.discounts.application.commands.set_cashback_enabled import (
    CashbackSwitched,
    SetCashbackEnabled,
    UnknownCashbackProvider,
)
from cava.core.discounts.application.ports.cashback_rule_repository import CashbackRuleRepository
from cava.core.discounts.domain.cashback_provider import CashbackProviderSwitch
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class SetCashbackEnabledHandler:
    def __init__(self, rules: CashbackRuleRepository, clock: Clock) -> None:
        self._rules = rules
        self._clock = clock

    def handle(self, request: SetCashbackEnabled) -> Result[CashbackSwitched, UnknownCashbackProvider]:
        known = self._rules.known_provider(request.provider)
        if known is None:
            return Err(UnknownCashbackProvider(request.provider))
        current = self._rules.switch_for(known.name)
        was_enabled = True if current is None else current.enabled
        if was_enabled == request.enabled:
            return Ok(CashbackSwitched(known.name, request.enabled, changed=False))
        self._rules.record_switch(CashbackProviderSwitch(known.name, request.enabled, self._clock.now()))
        return Ok(CashbackSwitched(known.name, request.enabled, changed=True))
