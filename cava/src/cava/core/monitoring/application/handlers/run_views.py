from cava.core.monitoring.application.queries.monitoring_run_view import (
    ListResultView,
    MonitoringRunView,
    SourceResultView,
)
from cava.core.monitoring.domain.monitoring_run import ListResult, MonitoringRun, SourceResult


def to_run_view(run: MonitoringRun) -> MonitoringRunView:
    return MonitoringRunView(
        run_id=run.run_id.value,
        status=run.status.value,
        trigger=run.trigger.value,
        due_at=run.due_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        skip_reason=None if run.skip_reason is None else run.skip_reason.value,
        failure_kind=run.failure_kind,
        failure_detail=run.failure_detail,
        sources=tuple(_source_view(source) for source in run.sources),
        lists=tuple(_list_view(result) for result in run.lists),
    )


def _source_view(source: SourceResult) -> SourceResultView:
    return SourceResultView(
        source=source.source,
        status=source.status.value,
        snapshots=source.snapshots,
        suspect_snapshots=source.suspect_snapshots,
        closed_listings=source.closed_listings,
        failed_reads=source.failed_reads,
        failure_kind=source.failure_kind,
        failure_detail=source.failure_detail,
        health=source.health,
    )


def _list_view(result: ListResult) -> ListResultView:
    return ListResultView(
        shopping_list_id=result.shopping_list_id,
        name=result.name,
        outcome=result.outcome.value,
        buy_plan_id=result.buy_plan_id,
        real_total=result.real_total,
        is_complete=result.is_complete,
        failure_kind=result.failure_kind,
        failure_detail=result.failure_detail,
    )
