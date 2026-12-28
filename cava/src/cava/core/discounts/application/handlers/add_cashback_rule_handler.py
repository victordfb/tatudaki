from cava.core.discounts.application.commands.add_cashback_rule import (
    AddCashbackRule,
    AddCashbackRuleError,
    AddCashbackRuleOutcome,
    InvalidCashbackRule,
    ProviderKindConflict,
    RuleAdded,
    RuleChanged,
    RuleUnchanged,
    UnknownCashbackSource,
)
from cava.core.discounts.application.handlers.rule_versioning import supersede, write
from cava.core.discounts.application.ports.cashback_rule_repository import CashbackRuleRepository
from cava.core.discounts.application.ports.known_sources import KnownSources
from cava.core.discounts.domain.cashback_rule import (
    CashbackKind,
    CashbackOrigin,
    CashbackRule,
    CashbackRuleId,
    InvalidCashbackRuleError,
    canonical_provider,
    end_of_day,
    provider_key,
)
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class AddCashbackRuleHandler:
    def __init__(self, rules: CashbackRuleRepository, known_sources: KnownSources, clock: Clock) -> None:
        self._rules = rules
        self._known_sources = known_sources
        self._clock = clock

    def handle(self, request: AddCashbackRule) -> Result[AddCashbackRuleOutcome, AddCashbackRuleError]:
        if not request.source.strip():
            return Err(InvalidCashbackRule("a cashback rule needs a source"))
        source = self._known_source(request.source)
        if source is None:
            return Err(UnknownCashbackSource(request.source))
        if not request.provider.strip():
            return Err(InvalidCashbackRule("a cashback rule needs a provider"))
        if request.valid_until is not None and request.valid_until < self._clock.today():
            return Err(InvalidCashbackRule(f"the last valid day {request.valid_until} is in the past"))
        known_provider = self._rules.known_provider(request.provider)
        provider = canonical_provider(request.provider) if known_provider is None else known_provider.name
        kind = CashbackKind(request.kind)
        if known_provider is not None and known_provider.kind is not kind:
            return Err(ProviderKindConflict(known_provider.name, known_provider.kind.value))
        if kind is CashbackKind.SOURCE_PROGRAM and provider_key(provider) != provider_key(source):
            return Err(InvalidCashbackRule(f"the program of {source} needs the provider to be {source}"))
        now = self._clock.now()
        current = self._rules.current(source, provider)
        try:
            candidate = CashbackRule(
                rule_id=CashbackRuleId.new(),
                source=source,
                provider=provider,
                kind=kind,
                percent=request.percent,
                origin=CashbackOrigin.MANUAL,
                version=self._rules.last_version(source, provider) + 1,
                created_at=now,
                cap=request.cap,
                minimum=request.minimum,
                valid_until=None if request.valid_until is None else end_of_day(request.valid_until),
                void_with_outside_coupons=request.void_with_outside_coupons,
            )
        except InvalidCashbackRuleError as invalid:
            return Err(InvalidCashbackRule(str(invalid)))
        if current is not None and current.origin is candidate.origin and current.terms_equal(candidate):
            return Ok(RuleUnchanged(current.version))
        write(self._rules, supersede(current, candidate, now))
        return Ok(RuleAdded(candidate.version) if candidate.version == 1 else RuleChanged(candidate.version))

    def _known_source(self, source: str) -> str | None:
        wanted = source.strip().casefold()
        return next((name for name in self._known_sources.names() if name.strip().casefold() == wanted), None)
