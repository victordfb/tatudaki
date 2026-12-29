import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from cava.desktop.messages import BAD_RUN_TIME, CEP_INVALID, DUPLICATE_RUN_TIME, NO_RUN_TIMES

type FieldName = Literal["workshop_cep", "run_times", "windows_notifications", "general"]

_TIME_OF_DAY = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_CEP_DIGITS = re.compile(r"[0-9]{8}")
_CEP_SEPARATORS = re.compile(r"[-\s]")


@dataclass(frozen=True, slots=True)
class SettingsForm:
    workshop_cep: str  # "" means not filled in yet
    run_times: tuple[str, ...]  # "HH:MM"
    windows_notifications: bool
    autostart: bool | None  # None: not available on this platform
    shipping_rule_count: int = 0
    shipping_estimate_count: int = 0


@dataclass(frozen=True, slots=True)
class SettingsOverview:
    form: SettingsForm
    data_directory: Path
    shipping_file: Path
    read_only: tuple[tuple[str, str], ...]
    problems: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FieldProblem:
    field: FieldName
    message: str


@dataclass(frozen=True, slots=True)
class Saved:
    pass


@dataclass(frozen=True, slots=True)
class NotSaved:
    problems: tuple[FieldProblem, ...]


type SaveOutcome = Saved | NotSaved


class SettingsGateway(Protocol):
    def load(self) -> SettingsOverview: ...

    def validate(self, form: SettingsForm) -> tuple[FieldProblem, ...]: ...

    def save(self, form: SettingsForm) -> SaveOutcome: ...


def normalize_cep(text: str) -> str:
    """`01310-100` and `01310 100` become `01310100`; anything else is left for the validation to reject."""
    return _CEP_SEPARATORS.sub("", text.strip())


def form_problems(form: SettingsForm) -> tuple[FieldProblem, ...]:
    """The pt-BR checks of the typed values; the gateway still runs the real parsers over the same values."""
    problems: list[FieldProblem] = []
    cep = normalize_cep(form.workshop_cep)
    if cep and _CEP_DIGITS.fullmatch(cep) is None:
        problems.append(FieldProblem("workshop_cep", CEP_INVALID))
    run_times_problem = _run_times_problem(form.run_times)
    if run_times_problem is not None:
        problems.append(FieldProblem("run_times", run_times_problem))
    return tuple(problems)


def _run_times_problem(run_times: tuple[str, ...]) -> str | None:
    if not run_times:
        return NO_RUN_TIMES
    for entry in run_times:
        if _TIME_OF_DAY.fullmatch(entry) is None:
            return BAD_RUN_TIME
    for entry in run_times:
        if run_times.count(entry) > 1:
            return DUPLICATE_RUN_TIME.format(time=entry)
    return None
