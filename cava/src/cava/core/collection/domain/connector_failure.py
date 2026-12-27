from dataclasses import dataclass, field
from enum import StrEnum

MAX_DETAIL_LENGTH = 500


class FailureKind(StrEnum):
    TIMEOUT = "timeout"
    UNREACHABLE = "unreachable"
    DISALLOWED = "disallowed"
    UNREADABLE = "unreadable"
    UNEXPECTED = "unexpected"
    HUMAN_CHECK = "human_check"  # the site asks for a person, such as with a captcha


@dataclass(frozen=True, slots=True)
class ConnectorFailure:
    """Why a source could not be read; the detail never holds page content, which may carry personal data."""

    kind: FailureKind
    detail: str
    # The address that failed, when several reads can depend on it. Neither stored nor compared.
    page: str | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        single_line = " ".join(self.detail.split())
        object.__setattr__(self, "detail", single_line[:MAX_DETAIL_LENGTH])
