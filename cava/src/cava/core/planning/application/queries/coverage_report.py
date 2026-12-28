from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from cava.core.planning.application.queries.read_shopping_list import UnreadableShoppingList
from cava.core.shared_kernel.messaging import Query

# Entry modules may import this module, so it carries primitives only, never planning-domain types.


type CoverageProblem = Literal["no_products", "identifier_conflict", "no_usable_identifier", "ambiguous_model"]


@dataclass(frozen=True, slots=True)
class CoverageProductView:
    product_id: UUID
    name: str


@dataclass(frozen=True, slots=True)
class CoverageLineView:
    line_number: int
    label: str
    products: tuple[CoverageProductView, ...]
    sources: tuple[str, ...]  # with a linked offer fresh enough for a plan, in the order the sources are registered
    awaiting_review: int  # listings that may be of the line's products, waiting for a person
    problem: CoverageProblem | None = None
    detail: str | None = None

    @property
    def found(self) -> bool:
        return bool(self.sources)


@dataclass(frozen=True, slots=True)
class SourceCoverageView:
    source: str
    lines_found: int


@dataclass(frozen=True, slots=True)
class CoverageReportView:
    lines: tuple[CoverageLineView, ...]
    by_source: tuple[SourceCoverageView, ...]  # every registered source, in order, also with none
    review_backlog: int  # distinct listings awaiting review over all the products of the list
    checked_at: datetime

    @property
    def found(self) -> int:
        return sum(line.found for line in self.lines)

    @property
    def total(self) -> int:
        return len(self.lines)

    @property
    def summary(self) -> str:
        count = len(self.by_source)
        return f"{self.found}/{self.total} found on {count} {'source' if count == 1 else 'sources'}"


@dataclass(frozen=True, slots=True)
class CoverageReport(Query[CoverageReportView, UnreadableShoppingList]):
    """For each line of a list, the sources with a linked, fresh offer. It reads only: nothing is collected,
    identified, created or saved."""

    content: str | bytes  # pasted text, or the bytes of a file, in the format of `ReadShoppingList`
