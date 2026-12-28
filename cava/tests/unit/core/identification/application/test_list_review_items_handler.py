from datetime import timedelta

import pytest

from cava.core.identification.application.queries.list_review_items import ReviewCandidateView, ReviewItemView
from tests.identification_world import NOW, IdentificationWorld, Read

EAN_1, EAN_2 = "0730143314442", "4006381333931"
SSD, OTHER_SSD = "WD Black SN770 1TB", "WD Black SN770 2TB NVMe"


@pytest.fixture
def world() -> IdentificationWorld:
    return IdentificationWorld()


def test_an_empty_queue_is_a_success(world: IdentificationWorld) -> None:
    assert world.queue() == ()


def test_an_item_shows_all_that_a_person_needs_to_judge(world: IdentificationWorld) -> None:
    one, two = world.product("One", EAN_1), world.product("Two", brand="WD", mpn="WDS-1")
    ssd = world.product(SSD)
    conflict = world.listing("Peça", "730143314442", brand="wd", model="SN770", mpn="wds 1")
    by_text = world.listing(OTHER_SSD, "0730143314443")
    world.identify()

    assert world.queue() == (
        ReviewItemView(
            item_id=world.open_item(conflict).item_id.value,
            opened_at=NOW,
            listing_id=conflict,
            source="kabum",
            title="Peça",
            url=f"https://shop.example/{conflict}",
            gtin="730143314442",  # as the page shows it
            brand="wd",
            model="SN770",
            mpn="wds 1",
            candidates=(
                ReviewCandidateView(one.value, "One", "EAN", None),
                ReviewCandidateView(two.value, "Two", "MPN", None),
            ),
        ),
        ReviewItemView(
            item_id=world.open_item(by_text).item_id.value,
            opened_at=NOW,
            listing_id=by_text,
            source="kabum",
            title=OTHER_SSD,
            url=f"https://shop.example/{by_text}",
            gtin="0730143314443",
            brand=None,
            model=None,
            mpn=None,
            candidates=(ReviewCandidateView(ssd.value, SSD, "TEXT", 66),),
        ),
    )


def test_an_earlier_answer_is_shown_as_the_reason(world: IdentificationWorld) -> None:
    one, two = world.product(SSD), world.product("Two", EAN_2)
    listing_id = world.listing(OTHER_SSD)
    world.identify()
    world.answered(listing_id, "same", one)
    world.shows(listing_id, gtin=EAN_2)
    world.identify()

    [item] = world.queue()

    assert item.candidates == (
        ReviewCandidateView(one.value, SSD, "ANSWER", None),
        ReviewCandidateView(two.value, "Two", "EAN", None),
    )


def test_the_oldest_question_comes_first_whatever_the_age_of_the_listing(world: IdentificationWorld) -> None:
    world.product(SSD)
    older, newer = world.listing(OTHER_SSD), world.listing(OTHER_SSD)
    world.identify(newer)
    world.clock.advance(timedelta(hours=1))
    world.identify(older)

    assert [item.listing_id for item in world.queue()] == [newer, older]


def test_items_of_closed_listings_are_hidden_until_they_reopen(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = world.listing(OTHER_SSD)
    world.identify()
    [item] = world.queue()

    world.close(listing_id)
    world.identify()
    assert world.queue() == ()

    world.shows(listing_id)
    assert world.queue() == (item,)


def test_answered_and_withdrawn_items_leave_the_queue(world: IdentificationWorld) -> None:
    world.product(SSD)
    answered, withdrawn = world.listing(OTHER_SSD), world.listing(OTHER_SSD, EAN_2)
    world.identify()
    assert len(world.queue()) == 2

    world.answered(answered, "ignore")
    world.product("Two", EAN_2)
    world.identify()

    assert world.queue() == ()
    assert world.review_items.open_item_of(withdrawn) is None


@pytest.mark.parametrize("read", ["open items", "open listings", "products"])
def test_what_a_run_adds_during_the_query_breaks_nothing(world: IdentificationWorld, read: Read) -> None:
    world.product(SSD)
    world.listing(OTHER_SSD)
    world.identify()
    before = world.queue()

    def run() -> None:
        world.product("WD Black SN770 500GB")  # a new candidate of the open item
        world.listing(OTHER_SSD)
        world.identify()

    world.meanwhile.after(read, run)

    assert world.queue() == before

    assert world.meanwhile.is_over
    assert [len(item.candidates) for item in world.queue()] == [2, 2]
