import uuid

from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.shared_kernel.result import Ok
from tests.unit.core.collection.application.test_collect_offers_handler import (
    EIGHT,
    KABUM,
    PICHAU,
    Collection,
    key,
    seen,
)


def stored_with_answers(collection: Collection, *external_ids: str, source=KABUM) -> None:  # type: ignore[no-untyped-def]
    for external_id in external_ids:
        observation = seen(external_id, source=source)
        collection.store(observation)
        collection.fakes[source].answer_refresh(key(external_id, source), Ok(seen(external_id, "90.00", source=source)))


def test_without_listing_ids_every_open_listing_is_read_as_before() -> None:
    collection = Collection(KABUM)
    stored_with_answers(collection, "a", "b")

    collection.handler.handle(CollectOffers())

    assert collection.fakes[KABUM].calls == [key("a"), key("b")]


def test_with_listing_ids_only_the_open_listings_listed_are_read() -> None:
    collection = Collection(KABUM)
    stored_with_answers(collection, "a", "b", "c")
    wanted = (collection.listing(key("a")).listing_id.value, collection.listing(key("c")).listing_id.value)

    result = collection.handler.handle(CollectOffers(sources=("kabum",), refresh_listing_ids=wanted))

    assert isinstance(result, Ok)
    assert collection.fakes[KABUM].calls == [key("a"), key("c")]
    assert collection.prices(key("a")) == ["100.00", "90.00"]
    assert collection.prices(key("b")) == ["100.00"]


def test_unknown_ids_are_ignored_and_a_run_with_nothing_to_read_is_still_a_completed_run() -> None:
    collection = Collection(KABUM)
    stored_with_answers(collection, "a")

    result = collection.handler.handle(CollectOffers(refresh_listing_ids=(uuid.uuid7(),)))

    assert isinstance(result, Ok)
    [outcome] = result.value.runs
    assert (outcome.status, outcome.snapshots) == ("completed", 0)
    assert collection.fakes[KABUM].calls == []


def test_an_empty_tuple_reads_no_listing_at_all() -> None:
    collection = Collection(KABUM)
    stored_with_answers(collection, "a")

    collection.handler.handle(CollectOffers(refresh_listing_ids=()))

    assert collection.fakes[KABUM].calls == []


def test_a_closed_listing_is_not_read_even_when_listed() -> None:
    collection = Collection(KABUM)
    stored_with_answers(collection, "a", "b")
    closed = collection.listing(key("a"))
    collection.listings.save(closed.closed(EIGHT))

    collection.handler.handle(
        CollectOffers(refresh_listing_ids=(closed.listing_id.value, collection.listing(key("b")).listing_id.value))
    )

    assert collection.fakes[KABUM].calls == [key("b")]


def test_the_ids_of_one_source_never_make_another_source_read_its_own_listings() -> None:
    collection = Collection(KABUM, PICHAU)
    stored_with_answers(collection, "k1", source=KABUM)
    stored_with_answers(collection, "p1", source=PICHAU)

    collection.handler.handle(
        CollectOffers(
            sources=("pichau",), refresh_listing_ids=(collection.listing(key("p1", PICHAU)).listing_id.value,)
        )
    )

    assert collection.fakes[KABUM].calls == []
    assert collection.fakes[PICHAU].calls == [key("p1", PICHAU)]


def test_searches_stay_as_given_next_to_the_listed_listings() -> None:
    collection = Collection(KABUM)
    stored_with_answers(collection, "a", "b")
    collection.fakes[KABUM].answer_search("ryzen", Ok(()))
    listed = (collection.listing(key("b")).listing_id.value,)

    collection.handler.handle(CollectOffers(searches=("ryzen",), refresh_listing_ids=listed))

    assert collection.fakes[KABUM].calls == [ProductQuery("ryzen"), key("b")]


def test_the_default_of_the_command_is_every_open_listing() -> None:
    assert CollectOffers().refresh_listing_ids is None
    assert CollectOffers(searches=("ryzen",), sources=("kabum",)).refresh_listing_ids is None
