import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum

from cava.core.shared_kernel.result import Err, Ok, Result

type PayloadValue = str | int | bool | None


@dataclass(frozen=True, slots=True)
class AlertId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> AlertId:
        return cls(uuid.uuid7())


class AlertType(StrEnum):
    CONNECTOR_FAILING = "connector_failing"
    CONNECTOR_BLOCKED = "connector_blocked"
    PLAN_READY = "plan_ready"
    PLAN_VERSION = "plan_version"
    DEADLINE_NOT_MET = "deadline_not_met"
    PLAN_INCOMPLETE = "plan_incomplete"
    LIST_CHEAPER = "list_cheaper"
    PRICE_BELOW_TARGET = "price_below_target"
    PRICE_90_DAY_LOW = "price_90_day_low"
    COUPON_LOWERS_LIST = "coupon_lowers_list"


def parse_alert_type(text: str) -> AlertType | None:
    try:
        return AlertType(text)
    except ValueError:
        return None


def normalized_subject(text: str) -> str:
    return text.strip()


@dataclass(frozen=True, slots=True)
class Alert:
    """It is open until its condition stops holding; one open alert per (type, subject) at most (BR-MON-12)."""

    alert_id: AlertId
    type: AlertType
    subject: str
    title: str
    payload: Mapping[str, PayloadValue]
    raised_at: datetime
    seen_at: datetime | None = None
    cleared_at: datetime | None = None

    @classmethod
    def raised(
        cls, type: AlertType, subject: str, title: str, payload: Mapping[str, PayloadValue], now: datetime
    ) -> Result[Alert, str]:
        clean_subject = normalized_subject(subject)
        if not clean_subject:
            return Err("the alert subject cannot be blank")
        if not title.strip():
            return Err("the alert title cannot be blank")
        for key, value in payload.items():
            if not isinstance(key, str) or not isinstance(value, str | int | bool | None):
                return Err(f"the alert payload entry '{key}' must be text, a number, a boolean or empty")
        return Ok(cls(AlertId.new(), type, clean_subject, title.strip(), dict(payload), now))

    @property
    def is_open(self) -> bool:
        return self.cleared_at is None

    def seen(self, now: datetime) -> Alert:
        return self if self.seen_at is not None else replace(self, seen_at=now)

    def cleared(self, now: datetime) -> Alert:
        return self if self.cleared_at is not None else replace(self, cleared_at=now)
