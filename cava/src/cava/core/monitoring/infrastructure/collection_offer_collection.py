from cava.core.collection.application.commands.collect_offers import (
    CollectOffers,
    InvalidCollectionRequest,
    OffersCollected,
    SourceRunOutcome,
)
from cava.core.monitoring.application.ports.run_stages import CollectionRejected
from cava.core.monitoring.domain.monitoring_run import SourceResult, SourceStatus
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok, Result


class CollectionOfferCollection:
    """Translates between monitoring and the collection context, which holds the rules."""

    def __init__(
        self, collect_offers: RequestHandler[CollectOffers, OffersCollected, InvalidCollectionRequest]
    ) -> None:
        self._collect_offers = collect_offers

    def collect(self, searches: tuple[str, ...]) -> Result[tuple[SourceResult, ...], CollectionRejected]:
        match self._collect_offers.handle(CollectOffers(searches=searches)):
            case Ok(collected):
                return Ok(tuple(_source_result_from(outcome) for outcome in collected.runs))
            case Err(invalid):
                return Err(CollectionRejected(invalid.problems))


def _source_result_from(outcome: SourceRunOutcome) -> SourceResult:
    return SourceResult(
        source=outcome.source,
        status=SourceStatus(outcome.status),
        snapshots=outcome.snapshots,
        suspect_snapshots=outcome.suspect_snapshots,
        closed_listings=outcome.closed_listings,
        failed_reads=outcome.failed_reads,
        failure_kind=outcome.failure_kind,
        failure_detail=outcome.failure_detail,
        health=outcome.health,
    )
