import re
from contextlib import AbstractContextManager
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from cava.core.shared_kernel.result import Result

MAX_DETAIL_LENGTH = 500


class CashbackFetchFailureKind(StrEnum):
    TIMEOUT = "timeout"
    UNREACHABLE = "unreachable"
    DISALLOWED = "disallowed"
    UNREADABLE = "unreadable"
    UNEXPECTED = "unexpected"
    HUMAN_CHECK = "human_check"


@dataclass(frozen=True, slots=True)
class CashbackFetchFailure:
    """Why a portal could not be read; the detail never holds page content."""

    kind: CashbackFetchFailureKind
    detail: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "detail", re.sub(r"\s+", " ", self.detail).strip()[:MAX_DETAIL_LENGTH])


@dataclass(frozen=True, slots=True)
class PortalRate:
    """One entry of a portal's store list; `percent` is None when its text could not be read."""

    store_name: str
    percent: Decimal | None
    text_ok: bool = True

    @property
    def is_readable(self) -> bool:
        return self.text_ok and self.percent is not None


class CashbackProvider(Protocol):
    def fetch(self) -> Result[tuple[PortalRate, ...], CashbackFetchFailure]:
        """Every store the portal lists, in one read."""
        ...


class CashbackProviders(Protocol):
    def names(self) -> tuple[str, ...]: ...

    def open(self, name: str) -> AbstractContextManager[CashbackProvider]:
        """The portal's provider for one run; leaving the context releases what it holds."""
        ...
