import re
from dataclasses import dataclass

_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@dataclass(frozen=True, slots=True, order=True)
class SourceId:
    """A lower-case slug, because it also names the source's browser profile folder."""

    value: str

    def __post_init__(self) -> None:
        if _SLUG.fullmatch(self.value) is None:
            raise ValueError(f'a source id is a lower-case slug such as "mercado-livre", got "{self.value}"')


@dataclass(frozen=True, slots=True)
class Source:
    source_id: SourceId
    name: str

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError(f"source {self.source_id.value} has a blank name")
