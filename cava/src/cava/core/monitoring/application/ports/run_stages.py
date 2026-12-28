from dataclasses import dataclass
from typing import Protocol

from cava.core.monitoring.application.ports.monitored_scope import SavedList
from cava.core.monitoring.domain.monitoring_run import ListResult, SourceResult
from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class CollectionRejected:
    problems: tuple[str, ...]

    @property
    def message(self) -> str:
        return "; ".join(self.problems)


class OfferCollection(Protocol):
    def collect(self, searches: tuple[str, ...]) -> Result[tuple[SourceResult, ...], CollectionRejected]:
        """Searches every source, then refreshes what each one lists; one result per source, failed ones included."""
        ...


class ListingIdentification(Protocol):
    def identify_all(self) -> None:
        """Links every open listing to a product, or to a review item."""
        ...


class ListReplanner(Protocol):
    def replan(self, saved_list: SavedList) -> ListResult:
        """A new plan for the list with what is stored now."""
        ...
