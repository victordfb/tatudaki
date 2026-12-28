import json
from collections.abc import Set
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cava.core.collection.domain.shipping import Cep
from cava.core.planning.domain.offer import FeeCharge
from cava.core.planning.domain.source_shipping import SourceShippingEstimate, SourceShippingRate
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class ShippingSettings:
    workshop_cep: Cep | None  # None: the CEP is not filled in yet, so there are no quotes
    rates: tuple[SourceShippingRate, ...]
    estimates: tuple[SourceShippingEstimate, ...]


@dataclass(frozen=True, slots=True)
class ShippingSettingsRejected:
    source: str  # file path or "<text>"
    reason: str

    @property
    def message(self) -> str:
        return f"{self.source}: {self.reason}"


def load_shipping_settings(path: Path | str) -> Result[ShippingSettings, ShippingSettingsRejected]:
    settings_path = Path(path)
    try:
        text = settings_path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return Err(ShippingSettingsRejected(str(settings_path), "cannot read the file: it is not valid UTF-8"))
    except OSError as error:
        reason = error.strerror or str(error)
        return Err(ShippingSettingsRejected(str(settings_path), f"cannot read the file: {reason}"))
    return parse_shipping_settings(text, source=str(settings_path))


def parse_shipping_settings(text: str, source: str = "<text>") -> Result[ShippingSettings, ShippingSettingsRejected]:
    try:
        return Ok(_shipping_settings_from(json.loads(text)))
    except json.JSONDecodeError as invalid_json:
        return Err(ShippingSettingsRejected(source, f"invalid JSON: {invalid_json}"))
    except _SettingsProblem as problem:
        return Err(ShippingSettingsRejected(source, problem.reason))
    except (ValueError, TypeError) as invariant_violation:
        return Err(ShippingSettingsRejected(source, str(invariant_violation)))


class _SettingsProblem(Exception):  # noqa: N818 - internal signal, never escapes this module
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


type _JsonObject = dict[str, Any]


def _shipping_settings_from(document: Any) -> ShippingSettings:
    where = "the document"
    settings = _object(document, where, required={"workshop_cep", "rules", "estimates"})
    workshop_cep = _cep_from(settings["workshop_cep"], f"'workshop_cep' in {where}")
    rates = [_rate_from(rule, f"rules[{index}]") for index, rule in enumerate(_require_list(settings, "rules", where))]
    estimates = [
        _estimate_from(estimate, f"estimates[{index}]")
        for index, estimate in enumerate(_require_list(settings, "estimates", where))
    ]
    _reject_duplicate_sources([rate.source for rate in rates], "rules")
    _reject_duplicate_sources([estimate.source for estimate in estimates], "estimates")
    return ShippingSettings(workshop_cep, tuple(rates), tuple(estimates))


def _rate_from(value: Any, where: str) -> SourceShippingRate:
    rule = _object(
        value,
        where,
        required={"source"},
        optional={"fee_per_order", "fee_per_item", "free_from"},
    )
    source = _require_source(rule, where)
    has_per_order, has_per_item = "fee_per_order" in rule, "fee_per_item" in rule
    if has_per_order == has_per_item:
        raise _SettingsProblem(
            f"a rule in {where} needs exactly one of 'fee_per_order' or 'fee_per_item', not both or neither"
        )
    fee_key = "fee_per_order" if has_per_order else "fee_per_item"
    fee = _money_from(rule[fee_key], f"'{fee_key}' in {where}")
    free_from_value = rule.get("free_from")
    free_from = None if free_from_value is None else _money_from(free_from_value, f"'free_from' in {where}")
    charge = FeeCharge.PER_ORDER if has_per_order else FeeCharge.PER_ITEM
    try:
        return SourceShippingRate(source, fee, free_from, charge)
    except (ValueError, TypeError) as problem:
        raise _SettingsProblem(f"{where}: {problem}") from None


def _estimate_from(value: Any, where: str) -> SourceShippingEstimate:
    estimate = _object(
        value,
        where,
        required={"source", "fee", "handling_business_days", "shipping_business_days"},
    )
    source = _require_source(estimate, where)
    fee = _money_from(estimate["fee"], f"'fee' in {where}")
    handling = _days_from(estimate["handling_business_days"], f"'handling_business_days' in {where}")
    shipping = _days_from(estimate["shipping_business_days"], f"'shipping_business_days' in {where}")
    try:
        return SourceShippingEstimate(source, fee, handling, shipping)
    except (ValueError, TypeError) as problem:
        raise _SettingsProblem(f"{where}: {problem}") from None


def _cep_from(value: Any, where: str) -> Cep | None:
    if not isinstance(value, str):
        raise _SettingsProblem(f"{where} must be a string of exactly 8 digits")
    if value == "":
        return None
    try:
        return Cep(value)
    except ValueError:
        raise _SettingsProblem(f'{where} must have exactly 8 digits, got "{value}"') from None


def _require_source(json_object: _JsonObject, where: str) -> str:
    source = _require_str(json_object, "source", where)
    if not source.strip():
        raise _SettingsProblem(f"'source' in {where} must not be blank")
    return source


def _money_from(value: Any, where: str) -> Money:
    if not isinstance(value, str):
        raise _SettingsProblem(f"{where} must be a decimal string")
    try:
        return Money.of(value)
    except ValueError, TypeError:
        raise _SettingsProblem(f'{where} must be a decimal string, got "{value}"') from None


def _days_from(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _SettingsProblem(f"{where} must be an integer")
    if value < 0:
        raise _SettingsProblem(f"{where} must not be negative")
    return value


def _reject_duplicate_sources(sources: list[str], list_name: str) -> None:
    seen: set[str] = set()
    for index, source in enumerate(sources):
        if source in seen:
            raise _SettingsProblem(f"duplicate source '{source}' in {list_name}[{index}]")
        seen.add(source)


def _object(value: Any, where: str, required: Set[str], optional: Set[str] = frozenset()) -> _JsonObject:
    if not isinstance(value, dict):
        raise _SettingsProblem(f"{where} must be an object")
    for key in value:
        if key not in required and key not in optional:
            raise _SettingsProblem(f"unknown key '{key}' in {where}")
    for key in sorted(required):
        if key not in value:
            raise _SettingsProblem(f"missing key '{key}' in {where}")
    return value


def _require_str(json_object: _JsonObject, key: str, where: str) -> str:
    value = json_object[key]
    if not isinstance(value, str):
        raise _SettingsProblem(f"'{key}' in {where} must be a string")
    return value


def _require_list(json_object: _JsonObject, key: str, where: str) -> list[Any]:
    value = json_object[key]
    if not isinstance(value, list):
        raise _SettingsProblem(f"'{key}' in {where} must be a list")
    return value
