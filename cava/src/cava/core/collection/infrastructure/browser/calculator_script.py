import re
from dataclasses import dataclass

_WEB_ADDRESS = re.compile(r"https?://\S+", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class OpenPage:
    url: str
    wait_for: str | None = None  # a CSS selector

    def __post_init__(self) -> None:
        if _WEB_ADDRESS.fullmatch(self.url) is None:
            raise ValueError(f'a script opens http or https addresses, got "{self.url}"')


@dataclass(frozen=True, slots=True)
class Fill:
    selector: str
    text: str


@dataclass(frozen=True, slots=True)
class Click:
    selector: str


@dataclass(frozen=True, slots=True)
class WaitFor:
    selector: str


type ScriptStep = OpenPage | Fill | Click | WaitFor


@dataclass(frozen=True, slots=True)
class CalculatorScript:
    """The few steps that lead to a shipping calculator's answer, in a browser that has nothing of the person's.

    Scripts stay inside the calculator: they never log in, check out or leave the source.
    """

    steps: tuple[ScriptStep, ...]

    def __post_init__(self) -> None:
        if not self.steps or not isinstance(self.steps[0], OpenPage):
            raise ValueError("a calculator script starts by opening a page")
