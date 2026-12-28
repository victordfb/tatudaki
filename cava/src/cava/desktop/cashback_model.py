from dataclasses import dataclass
from typing import Literal

from cava.core.discounts.application.commands.add_cashback_rule import AddCashbackRule
from cava.core.discounts.application.queries.list_cashback_rules import CashbackRuleView
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from cava.desktop.formatting import (
    INVALID_DATE,
    format_date,
    format_money,
    format_rate,
    parse_deadline,
    parse_optional_amount,
    parse_percent,
)
from cava.desktop.messages import (
    CAP_TEXT,
    CASHBACK_FIELD_PROVIDER_MISSING,
    CASHBACK_FIELD_SOURCE_MISSING,
    COUPON_FIELD_VALUE_MISSING,
    ORIGIN_MANUAL,
    ORIGIN_PORTAL,
    PROVIDER_OFF,
    PROVIDER_ON,
    RULE_MINIMUM,
    RULE_UNTIL,
    RULE_VERSION,
    RULE_VOID,
    rule_kind_name,
)


@dataclass(frozen=True, slots=True)
class CashbackRuleRowModel:
    source: str
    provider: str
    label: str
    kind: str
    terms: str
    status: str
    origin: str
    version_text: str
    provider_enabled: bool
    void_text: str | None


def build_cashback_rows(views: tuple[CashbackRuleView, ...]) -> tuple[CashbackRuleRowModel, ...]:
    return tuple(_row(view) for view in views)


def _row(view: CashbackRuleView) -> CashbackRuleRowModel:
    details = []
    if view.cap is not None:
        details.append(CAP_TEXT.format(cap=format_money(view.cap)))
    if view.minimum is not None:
        details.append(RULE_MINIMUM.format(minimum=format_money(view.minimum)))
    if view.valid_until is not None:
        details.append(RULE_UNTIL.format(day=format_date(view.valid_until)))
    rate = format_rate(view.percent)
    return CashbackRuleRowModel(
        source=view.source,
        provider=view.provider,
        label=f"{view.source} / {view.provider}",
        kind=rule_kind_name(view.kind),
        terms=f"{rate} ({', '.join(details)})" if details else rate,
        status=PROVIDER_ON if view.provider_enabled else PROVIDER_OFF,
        origin=ORIGIN_PORTAL if view.origin == "portal" else ORIGIN_MANUAL,
        version_text=RULE_VERSION.format(version=view.version),
        provider_enabled=view.provider_enabled,
        void_text=RULE_VOID if view.void_with_outside_coupons else None,
    )


@dataclass(slots=True)
class CashbackForm:
    source: str = ""
    provider: str = ""
    kind: Literal["portal", "source_program"] = "portal"
    percent: str = ""
    cap: str = ""
    minimum: str = ""
    valid_until: str = ""
    void_with_outside_coupons: bool = False

    def to_command(self) -> Result[AddCashbackRule, str]:
        source = self.source.strip()
        provider = self.provider.strip()
        if not source:
            return Err(CASHBACK_FIELD_SOURCE_MISSING)
        if not provider:
            return Err(CASHBACK_FIELD_PROVIDER_MISSING)
        if not self.percent.strip():
            return Err(COUPON_FIELD_VALUE_MISSING)
        match parse_percent(self.percent):
            case Err(message):
                return Err(message)
            case Ok(percent):
                pass
        cap: Money | None
        match parse_optional_amount(self.cap):
            case Err(message):
                return Err(message)
            case Ok(cap):
                pass
        minimum: Money | None
        match parse_optional_amount(self.minimum):
            case Err(message):
                return Err(message)
            case Ok(minimum):
                pass
        match parse_deadline(self.valid_until):
            case Err():
                return Err(INVALID_DATE)
            case Ok(valid_until):
                pass
        return Ok(
            AddCashbackRule(
                source=source,
                provider=provider,
                kind=self.kind,
                percent=percent,
                cap=cap,
                minimum=minimum,
                valid_until=valid_until,
                void_with_outside_coupons=self.void_with_outside_coupons,
            )
        )
