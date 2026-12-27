"""When a source is Healthy, Failing or Blocked: one test per rule, from each health it could have before."""

import dataclasses
from datetime import UTC, datetime, timedelta

import pytest

from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.collection.domain.source import SourceId
from cava.core.collection.domain.source_health import HealthReason, SourceHealth
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

PICHAU = SourceId("pichau")
MONDAY = datetime(2026, 12, 21, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
TUESDAY, WEDNESDAY = MONDAY + timedelta(days=1), MONDAY + timedelta(days=2)
HEALTHY, FAILING, BLOCKED = ConnectorHealth.HEALTHY, ConnectorHealth.FAILING, ConnectorHealth.BLOCKED
CAUSES = [kind for kind in FailureKind if kind is not FailureKind.HUMAN_CHECK]


def finished(reads: str, at: datetime = WEDNESDAY, cause: FailureKind = FailureKind.UNREADABLE) -> CollectionRun:
    """One letter per read: s for succeeded, f for failed, h for a human check."""
    run = CollectionRun.start(PICHAU, at - timedelta(minutes=5))
    for read in reads:
        kind = FailureKind.HUMAN_CHECK if read == "h" else cause
        run = run.read_succeeded() if read == "s" else run.read_failed(ConnectorFailure(kind, "why"))
    return run.finish(at)


def after(run: CollectionRun, results: int, previous: SourceHealth | None = None) -> SourceHealth:
    health = SourceHealth.after(run, results, previous)
    assert health is not None
    return health


WAS_HEALTHY = after(finished("s", MONDAY), 48)
WAS_HEALTHY_AND_EMPTY = after(finished("s", MONDAY), 0)
WAS_FAILING = after(finished("fff", TUESDAY), 0, WAS_HEALTHY)
WAS_ALWAYS_FAILING = after(finished("fff", TUESDAY), 0)
WAS_BLOCKED = after(finished("h", TUESDAY), 0, WAS_HEALTHY)
WAS_BLOCKED_WHILE_FAILING = after(finished("h", TUESDAY + timedelta(hours=3)), 0, WAS_FAILING)
EVERY_PREVIOUS = [
    None,
    WAS_HEALTHY,
    WAS_HEALTHY_AND_EMPTY,
    WAS_FAILING,
    WAS_ALWAYS_FAILING,
    WAS_BLOCKED,
    WAS_BLOCKED_WHILE_FAILING,
]


@pytest.mark.parametrize("previous", EVERY_PREVIOUS)
@pytest.mark.parametrize("results", [0, 1, 48])
def test_a_human_check_blocks_the_source_even_with_results(results: int, previous: SourceHealth | None) -> None:
    health = after(finished("sh"), results, previous)

    assert (health.health, health.reason) == (BLOCKED, HealthReason.HUMAN_CHECK)
    assert health.last_run_results == results


@pytest.mark.parametrize("previous", EVERY_PREVIOUS)
@pytest.mark.parametrize("reads", ["s", "sff", "sfff"])  # the last one is a failed run
def test_one_result_is_enough_to_be_healthy(reads: str, previous: SourceHealth | None) -> None:
    run = finished(reads)

    health = after(run, 1, previous)

    assert (health.health, health.reason, health.offers_are_stale) == (HEALTHY, None, False)
    assert (health.last_healthy_at, health.last_healthy_results) == (WEDNESDAY, 1)
    assert (health.checked_at, health.last_run_id, health.last_run_results) == (WEDNESDAY, run.run_id, 1)


@pytest.mark.parametrize("previous", EVERY_PREVIOUS)
@pytest.mark.parametrize("cause", CAUSES)
def test_a_failed_run_without_results_is_failing_whatever_the_cause(
    cause: FailureKind, previous: SourceHealth | None
) -> None:
    health = after(finished("f", cause=cause), 0, previous)

    assert (health.health, health.reason, health.offers_are_stale) == (FAILING, HealthReason.RUN_FAILED, True)


@pytest.mark.parametrize("previous", [WAS_HEALTHY, WAS_FAILING, WAS_BLOCKED, WAS_BLOCKED_WHILE_FAILING])
def test_a_completed_run_without_results_is_failing_when_the_last_healthy_run_had_some(previous: SourceHealth) -> None:
    health = after(finished("s"), 0, previous)

    assert (health.health, health.reason, health.offers_are_stale) == (FAILING, HealthReason.NO_RESULTS, True)
    assert (health.last_healthy_at, health.last_healthy_results) == (MONDAY, 48)


@pytest.mark.parametrize("previous", [None, WAS_HEALTHY_AND_EMPTY, WAS_ALWAYS_FAILING])
def test_a_completed_run_without_results_is_healthy_when_none_were_expected(previous: SourceHealth | None) -> None:
    health = after(finished("s"), 0, previous)

    assert (health.health, health.reason, health.offers_are_stale) == (HEALTHY, None, False)
    assert (health.last_healthy_at, health.last_healthy_results) == (WEDNESDAY, 0)


@pytest.mark.parametrize("previous", EVERY_PREVIOUS)
def test_a_run_that_asked_for_nothing_changes_nothing(previous: SourceHealth | None) -> None:
    assert SourceHealth.after(finished(""), 0, previous) is previous


@pytest.mark.parametrize("previous", EVERY_PREVIOUS)
def test_a_connector_that_cannot_be_opened_makes_its_source_failing(previous: SourceHealth | None) -> None:
    no_browser = ConnectorFailure(FailureKind.UNEXPECTED, "no browser")
    run = CollectionRun.start(PICHAU, TUESDAY).fail(no_browser, WEDNESDAY)

    health = after(run, 0, previous)

    assert (health.health, health.reason) == (FAILING, HealthReason.RUN_FAILED)


@pytest.mark.parametrize(
    ("previous", "stale"),
    [
        (None, False),
        (WAS_HEALTHY, False),
        (WAS_BLOCKED, False),
        (WAS_FAILING, True),
        (WAS_BLOCKED_WHILE_FAILING, True),
    ],
)
def test_a_blocked_source_keeps_its_offers_as_they_were(previous: SourceHealth | None, stale: bool) -> None:
    assert after(finished("h"), 0, previous).offers_are_stale is stale


@pytest.mark.parametrize(
    ("previous", "reads", "results", "since"),
    [
        (None, "s", 1, WEDNESDAY),
        (WAS_HEALTHY, "s", 1, MONDAY),
        (WAS_FAILING, "s", 1, WEDNESDAY),
        (WAS_BLOCKED, "s", 1, WEDNESDAY),
        (WAS_HEALTHY, "f", 0, WEDNESDAY),
        (WAS_FAILING, "f", 0, TUESDAY),
        (WAS_FAILING, "s", 0, TUESDAY),  # another reason, the same health
        (WAS_BLOCKED, "f", 0, WEDNESDAY),
        (WAS_HEALTHY, "h", 0, WEDNESDAY),
        (WAS_FAILING, "h", 0, WEDNESDAY),
        (WAS_BLOCKED, "h", 0, TUESDAY),
    ],
)
def test_since_is_when_the_current_health_began(
    previous: SourceHealth | None, reads: str, results: int, since: datetime
) -> None:
    health = after(finished(reads), results, previous)

    assert (health.since, health.checked_at) == (since, WEDNESDAY)


@pytest.mark.parametrize("reads", ["f", "h"])
def test_a_bad_run_keeps_the_last_healthy_one(reads: str) -> None:
    health = after(finished(reads), 0, WAS_HEALTHY)

    assert (health.last_healthy_at, health.last_healthy_results) == (MONDAY, 48)


@pytest.mark.parametrize("reads", ["f", "h"])
def test_a_source_that_was_never_healthy_has_no_last_healthy_run(reads: str) -> None:
    health = after(finished(reads), 0)

    assert (health.last_healthy_at, health.last_healthy_results) == (None, None)


def test_only_a_finished_run_of_the_same_source_decides() -> None:
    with pytest.raises(ValueError, match="not finished"):
        SourceHealth.after(CollectionRun.start(PICHAU, MONDAY), 0, None)
    with pytest.raises(ValueError, match="belongs to pichau"):
        SourceHealth.after(CollectionRun.start(SourceId("kabum"), MONDAY).finish(MONDAY), 0, WAS_HEALTHY)


@pytest.mark.parametrize(
    "contradiction",
    [
        {"reason": HealthReason.NO_RESULTS},
        {"health": FAILING, "offers_are_stale": True},
        {"health": FAILING, "reason": HealthReason.NO_RESULTS},
        {"offers_are_stale": True},
        {"last_healthy_at": None},
        {"last_healthy_results": None},
        {"last_run_results": -1},
        {"last_healthy_results": -1},
    ],
)
def test_contradictory_health_is_rejected(contradiction: dict[str, object]) -> None:
    with pytest.raises(ValueError, match=r"cannot have|come together"):
        dataclasses.replace(WAS_HEALTHY, **contradiction)  # type: ignore[arg-type]


def test_times_are_kept_in_sao_paulo_time() -> None:
    noon = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)

    health = SourceHealth(PICHAU, HEALTHY, None, False, noon, noon, CollectionRunId.new(), 1, noon, 1)

    for instant in (health.since, health.checked_at, health.last_healthy_at):
        assert instant is not None
        assert (instant.tzinfo, instant.hour) == (BUSINESS_TIME_ZONE, 9)
