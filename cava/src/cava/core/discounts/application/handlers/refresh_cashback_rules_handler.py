import unicodedata
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from cava.core.discounts.application.commands.refresh_cashback_rules import (
    CashbackProviderFailed,
    CashbackRefreshSummary,
    RefreshCashbackRules,
    RefreshCashbackRulesError,
    UnknownCashbackPortal,
)
from cava.core.discounts.application.handlers.rule_versioning import VersionWrite, supersede, write
from cava.core.discounts.application.ports.cashback_providers import (
    CashbackFetchFailureKind,
    CashbackProviders,
    PortalRate,
)
from cava.core.discounts.application.ports.cashback_rule_repository import CashbackRuleRepository
from cava.core.discounts.application.ports.known_sources import KnownSources
from cava.core.discounts.domain.cashback_rule import (
    CashbackKind,
    CashbackOrigin,
    CashbackRule,
    CashbackRuleId,
    InvalidCashbackRuleError,
    provider_key,
)
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class RefreshCashbackRulesHandler:
    def __init__(
        self, rules: CashbackRuleRepository, providers: CashbackProviders, known_sources: KnownSources, clock: Clock
    ) -> None:
        self._rules = rules
        self._providers = providers
        self._known_sources = known_sources
        self._clock = clock

    def handle(self, request: RefreshCashbackRules) -> Result[CashbackRefreshSummary, RefreshCashbackRulesError]:
        wanted = _folded(request.provider)
        portal = next((name for name in self._providers.names() if _folded(name) == wanted), None)
        if portal is None:
            return Err(UnknownCashbackPortal(request.provider))
        with self._providers.open(portal) as provider:
            fetched = provider.fetch()
        if isinstance(fetched, Err):
            return Err(CashbackProviderFailed(fetched.error.kind.value, fetched.error.detail))
        if not fetched.value:
            return Err(CashbackProviderFailed(CashbackFetchFailureKind.UNREADABLE.value, "the page lists no stores"))
        known = self._rules.known_provider(portal)
        if known is not None and known.kind is not CashbackKind.PORTAL:
            detail = f"{known.name} already has {known.kind.value} rules"
            return Err(CashbackProviderFailed(CashbackFetchFailureKind.UNEXPECTED.value, detail))
        return Ok(self._apply(portal if known is None else known.name, fetched.value))

    def _apply(self, provider: str, rates: tuple[PortalRate, ...]) -> CashbackRefreshSummary:
        now = self._clock.now()
        source_by_key = {_folded(name): name for name in self._known_sources.names()}
        entries: dict[str, list[PortalRate]] = defaultdict(list)
        ignored_stores = 0
        unreadable = 0
        for rate in rates:
            source = source_by_key.get(_folded(rate.store_name))
            if source is not None:
                entries[source].append(rate)
            elif rate.store_name.strip():
                ignored_stores += 1
            else:
                unreadable += 1
        added = changed = unchanged = skipped_manual = 0
        writes: list[VersionWrite] = []
        for source, source_entries in entries.items():
            percent = _single_percent(source_entries)
            if percent is None:
                unreadable += 1
                continue
            current = self._rules.current(source, provider)
            if current is not None and current.origin is CashbackOrigin.MANUAL:
                skipped_manual += 1
                continue
            new = self._rule_of(source, provider, percent, now)
            if new is None:
                unreadable += 1
            elif current is not None and current.terms_equal(new):
                unchanged += 1
            else:
                added, changed = (added + 1, changed) if current is None else (added, changed + 1)
                writes.append(supersede(current, new, now))
        ended_writes = [
            VersionWrite(((rule.rule_id, now),), ())
            for rule in self._rules.all_for_listing(include_history=False)
            if rule.provider_key == provider_key(provider)
            and rule.origin is CashbackOrigin.PORTAL
            and rule.source not in entries
        ]
        write(self._rules, *writes, *ended_writes)
        return CashbackRefreshSummary(
            added=added,
            changed=changed,
            unchanged=unchanged,
            ended=len(ended_writes),
            skipped_manual=skipped_manual,
            ignored_stores=ignored_stores,
            unreadable=unreadable,
        )

    def _rule_of(self, source: str, provider: str, percent: Decimal, now: datetime) -> CashbackRule | None:
        try:
            return CashbackRule(
                rule_id=CashbackRuleId.new(),
                source=source,
                provider=provider,
                kind=CashbackKind.PORTAL,
                percent=percent,
                origin=CashbackOrigin.PORTAL,
                version=self._rules.last_version(source, provider) + 1,
                created_at=now,
            )
        except InvalidCashbackRuleError:
            return None


def _single_percent(entries: list[PortalRate]) -> Decimal | None:
    """A store listed twice, or with an entry that cannot be read, is never guessed (D11)."""
    if len(entries) != 1 or not entries[0].is_readable:
        return None
    return entries[0].percent


def _folded(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).strip().casefold()
