from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.domain.connector_health import ConnectorHealth
from cava.core.shared_kernel.result import Err, Ok
from tests.unit.core.collection.application.test_collect_offers_handler import (
    ELEVEN,
    HUMAN_CHECK,
    KABUM,
    TIMEOUT,
    Collection,
    key,
    seen,
)


def failing_refresh_of(collection: Collection) -> None:
    collection.store(seen("a"))
    collection.fakes[KABUM].answer_refresh(key("a"), Err(TIMEOUT))


def run(collection: Collection, *, failures_count_as_health: bool):  # type: ignore[no-untyped-def]
    result = collection.handler.handle(CollectOffers(failures_count_as_health=failures_count_as_health))
    assert isinstance(result, Ok)
    [outcome] = result.value.runs
    return outcome


def test_the_command_counts_failures_as_health_by_default() -> None:
    assert CollectOffers().failures_count_as_health is True


def test_by_default_a_failed_run_saves_the_failing_health() -> None:
    collection = Collection(KABUM)
    failing_refresh_of(collection)

    outcome = run(collection, failures_count_as_health=True)

    health = collection.health_of()
    assert health is not None
    assert (outcome.status, outcome.health, health.health) == ("failed", "failing", ConnectorHealth.FAILING)


def test_without_counting_failures_a_failed_run_saves_no_failing_health_but_still_reports_it() -> None:
    collection = Collection(KABUM)
    failing_refresh_of(collection)

    outcome = run(collection, failures_count_as_health=False)

    assert (outcome.status, outcome.health) == ("failed", "failing")
    assert collection.health_of() is None


def test_without_counting_failures_the_health_stored_before_is_left_as_it_was() -> None:
    collection = Collection(KABUM)
    collection.store(seen("a"))
    collection.fakes[KABUM].answer_refresh(key("a"), Ok(seen("a", "90.00", at=ELEVEN)))
    run(collection, failures_count_as_health=True)
    before = collection.health_of()
    assert before is not None
    assert before.health is ConnectorHealth.HEALTHY
    collection.fakes[KABUM].answer_refresh(key("a"), Err(TIMEOUT))

    run(collection, failures_count_as_health=False)

    assert collection.health_of() == before


def test_without_counting_failures_a_human_check_still_saves_blocked() -> None:
    collection = Collection(KABUM)
    collection.store(seen("a"))
    collection.fakes[KABUM].answer_refresh(key("a"), Err(HUMAN_CHECK))

    outcome = run(collection, failures_count_as_health=False)

    health = collection.health_of()
    assert health is not None
    assert (outcome.health, health.health) == ("blocked", ConnectorHealth.BLOCKED)


def test_without_counting_failures_a_healthy_result_is_still_saved() -> None:
    collection = Collection(KABUM)
    collection.store(seen("a"))
    collection.fakes[KABUM].answer_refresh(key("a"), Ok(seen("a", "90.00", at=ELEVEN)))

    outcome = run(collection, failures_count_as_health=False)

    health = collection.health_of()
    assert health is not None
    assert (outcome.health, health.health) == ("healthy", ConnectorHealth.HEALTHY)


def test_without_counting_failures_the_failed_run_itself_is_still_stored() -> None:
    collection = Collection(KABUM)
    failing_refresh_of(collection)

    outcome = run(collection, failures_count_as_health=False)

    assert collection.run_of(outcome).failed_reads == 1
