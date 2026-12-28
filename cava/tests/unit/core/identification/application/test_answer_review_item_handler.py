import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from uuid import UUID

import pytest

from cava.core.identification.application.commands.answer_review_item import (
    AnswerReviewItemError,
    InvalidReviewAnswer,
    ProductNotFound,
    ReviewItemClosed,
    ReviewItemNotFound,
    ReviewItemOutdated,
)
from cava.core.identification.application.commands.identify_product import ListingIdentification
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.review_item import AnswerKind, JudgedCodes, ReviewAnswer, ReviewItem
from cava.core.shared_kernel.result import Err
from tests.identification_world import NOW, Answer, AnswerStep, DatabaseDownError, IdentificationWorld

EAN_1, EAN_2, UNKNOWN_EAN = "0730143314442", "4006381333931", "5901234123457"
HOUR = timedelta(hours=1)
SSD, OTHER_SSD = "WD Black SN770 1TB", "WD Black SN770 2TB NVMe"


@pytest.fixture
def world() -> IdentificationWorld:
    return IdentificationWorld()


def asked_about(world: IdentificationWorld, gtin: str | None = None, **codes: str | None) -> UUID:
    listing_id = world.listing(OTHER_SSD, gtin, **codes)  # type: ignore[arg-type]
    assert world.outcome_of(listing_id) in ("doubtful", "conflict")
    return listing_id


def product_of(world: IdentificationWorld, listing_id: UUID) -> Product:
    product_id = world.seen(listing_id).product_id
    assert product_id is not None
    product = world.products.get(product_id)
    assert product is not None
    return product


@pytest.mark.parametrize("a_candidate", [True, False])
def test_same_links_at_once_to_any_known_product(world: IdentificationWorld, a_candidate: bool) -> None:
    candidate, other = world.product(SSD), world.product("Cadeira")
    listing_id = asked_about(world, UNKNOWN_EAN)
    item, chosen = world.open_item(listing_id), candidate if a_candidate else other
    world.clock.advance(HOUR)

    assert world.answered(listing_id, "same", chosen) == ListingIdentification(
        listing_id, "linked", product_id=chosen.value, basis="ANSWER"
    )

    assert world.seen(listing_id).product_id == chosen
    assert world.queue() == ()
    stored = world.review_items.latest_answered_of(listing_id)
    assert stored == item.answered(ReviewAnswer(AnswerKind.SAME, chosen), NOW + HOUR)
    known = world.products.get(chosen)
    assert known is not None
    assert known.identifiers == ProductIdentifiers()  # it does not learn the listing's codes


def test_different_leaves_no_link_until_a_later_product_has_the_ean(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = asked_about(world, EAN_2)

    assert world.answered(listing_id, "different") == ListingIdentification(listing_id, "unmatched")
    assert world.outcome_of(listing_id) == "unmatched"
    assert world.queue() == ()

    later = world.product("Outro", EAN_2)
    assert world.outcome_of(listing_id) == "linked by EAN"
    assert world.seen(listing_id).product_id == later


def test_different_is_never_asked_again_also_about_a_new_close_product(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = asked_about(world)
    world.answered(listing_id, "different")

    world.product("WD Black SN770 500GB")

    assert world.outcome_of(listing_id) == "unmatched"
    assert world.queue() == ()


def test_different_lets_another_product_link_by_text(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = asked_about(world)
    world.answered(listing_id, "different")

    right = world.product(OTHER_SSD, brand="WD", model="Black SN770 2TB")

    assert world.outcome_of(listing_id) == "linked by TEXT"
    assert world.seen(listing_id).product_id == right


def test_a_rejected_twin_does_not_stop_a_later_product_from_linking_by_text(world: IdentificationWorld) -> None:
    def twin() -> ProductId:
        return world.product(OTHER_SSD, brand="WD", model="Black SN770 2TB")

    twin()
    twin()
    listing_id = asked_about(world)
    world.answered(listing_id, "different")

    third = twin()

    assert world.outcome_of(listing_id) == "linked by TEXT"
    assert world.seen(listing_id).product_id == third


def test_different_over_a_conflict_links_neither_product(world: IdentificationWorld) -> None:
    world.product("One", EAN_1)
    world.product("Two", brand="WD", mpn="WDS-1")
    listing_id = asked_about(world, EAN_1, brand="WD", mpn="WDS-1")

    assert world.answered(listing_id, "different").outcome == "unmatched"
    assert world.outcome_of(listing_id) == "unmatched"
    assert world.queue() == ()


def test_new_creates_the_product_of_the_listing_and_links_it(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = asked_about(world, EAN_2, brand="WD", model="SN770", mpn="WDS-2")
    twin = world.listing("Outro anúncio", EAN_2)

    entry = world.answered(listing_id, "new")

    product = product_of(world, listing_id)
    assert entry == ListingIdentification(listing_id, "linked", product_id=product.product_id.value, basis="ANSWER")
    assert product.name == OTHER_SSD
    assert product.identifiers == ProductIdentifiers.from_texts((EAN_2,), "WD", "SN770", "WDS-2")
    assert len(world.products.all()) == 2
    assert world.outcome_of(twin) == "linked by EAN"
    assert world.seen(twin).product_id == product.product_id


def test_new_leaves_out_unusable_codes(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = asked_about(world, "0730143314443", mpn="WDS-2")  # a wrong check digit, and an MPN without a brand

    world.answered(listing_id, "new")

    assert product_of(world, listing_id).identifiers == ProductIdentifiers()


def test_new_over_a_conflict_takes_neither_code(world: IdentificationWorld) -> None:
    one, two = world.product("One", EAN_1), world.product("Two", brand="WD", mpn="WDS-1")
    listing_id = asked_about(world, EAN_1, brand="WD", model="SN770", mpn="WDS-1")

    world.answered(listing_id, "new")

    product = product_of(world, listing_id)
    assert product.product_id not in (one, two)
    assert product.identifiers == ProductIdentifiers.from_texts((), "WD", "SN770")
    assert world.outcome_of(listing_id) == "linked by ANSWER"


def test_new_keeps_the_code_that_nobody_owns(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = asked_about(world, EAN_2, brand="WD", mpn="WDS-1")
    owner = world.product("Two", brand="wd", mpn="wds1")  # added after the item was updated

    world.answered(listing_id, "new")

    product = product_of(world, listing_id)
    assert product.product_id != owner
    assert product.identifiers == ProductIdentifiers.from_texts((EAN_2,))


def test_ignore_leaves_no_link_and_no_question(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = asked_about(world)

    assert world.answered(listing_id, "ignore") == ListingIdentification(listing_id, "ignored")
    assert world.outcome_of(listing_id) == "ignored"
    assert world.queue() == ()


def refused(
    world: IdentificationWorld, item: ReviewItem, answer: Answer, product: ProductId | None = None
) -> AnswerReviewItemError:
    """The error, after checking that nothing was stored."""
    listing, decision = world.seen(item.listing_id), world.decisions.get(item.listing_id)
    known, stored = world.products.all(), world.review_items.get(item.item_id)
    world.writes.done.clear()

    result = world.answer(item, answer, product)

    assert isinstance(result, Err)
    assert world.writes.done == []
    assert (world.seen(item.listing_id), world.decisions.get(item.listing_id)) == (listing, decision)
    assert (world.products.all(), world.review_items.get(item.item_id)) == (known, stored)
    return result.error


def test_an_unknown_item_is_an_error(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = asked_about(world)
    unknown = ReviewItem.opened(listing_id, JudgedCodes(), (), NOW)

    error = refused(world, unknown, "ignore")

    assert error == ReviewItemNotFound(unknown.item_id.value)
    assert error.message == f"review item {unknown.item_id.value} does not exist"


@pytest.mark.parametrize("withdrawn", [False, True])
def test_a_closed_item_is_an_error(world: IdentificationWorld, withdrawn: bool) -> None:
    product = world.product(SSD)
    listing_id = asked_about(world, EAN_2)
    item = world.open_item(listing_id)
    if withdrawn:
        world.product("Outro", EAN_2)
        world.identify()
    else:
        world.answered(listing_id, "ignore")

    error = refused(world, item, "same", product)

    assert error == ReviewItemClosed(item.item_id.value)
    assert error.message == f"review item {item.item_id.value} is already closed"


def test_same_needs_a_known_product(world: IdentificationWorld) -> None:
    world.product(SSD)
    item, unknown = world.open_item(asked_about(world)), ProductId(uuid.uuid7())

    assert refused(world, item, "same") == InvalidReviewAnswer('the answer "same" needs a product')
    error = refused(world, item, "same", unknown)
    assert error == ProductNotFound(unknown.value)
    assert error.message == f"product {unknown.value} does not exist"


@pytest.mark.parametrize("answer", ["different", "new", "ignore"])
def test_the_other_answers_take_no_product(world: IdentificationWorld, answer: Answer) -> None:
    product = world.product(SSD)
    item = world.open_item(asked_about(world))

    error = refused(world, item, answer, product)

    assert error == InvalidReviewAnswer(f'the answer "{answer}" takes no product')
    assert error.message == f'the answer "{answer}" takes no product'


@pytest.mark.parametrize("answer", ["same", "different", "new", "ignore"])
@pytest.mark.parametrize("change", [{"gtin": EAN_1}, {"mpn": "WDS-9"}], ids=str)
def test_an_answer_for_codes_that_changed_is_refused_until_the_item_is_updated(
    world: IdentificationWorld, answer: Answer, change: dict[str, str | None]
) -> None:
    known = world.product(SSD)
    listing_id = asked_about(world, EAN_2)
    item, product = world.open_item(listing_id), known if answer == "same" else None
    world.shows(listing_id, **change)

    error = refused(world, item, answer, product)

    assert error == ReviewItemOutdated(item.item_id.value)
    assert str(item.item_id.value) in error.message
    world.identify()
    world.answered(listing_id, answer, product)


@pytest.mark.parametrize("change", [{"gtin": "4006381333931 "}, {"gtin": None}, {"title": "Outro"}], ids=str)
def test_what_is_no_change_of_codes_does_not_refuse_an_answer(
    world: IdentificationWorld, change: dict[str, str | None]
) -> None:
    product = world.product(SSD)
    listing_id = asked_about(world, EAN_2)
    world.shows(listing_id, **change)

    assert world.answered(listing_id, "same", product).basis == "ANSWER"


def test_the_item_of_a_closed_listing_can_be_answered(world: IdentificationWorld) -> None:
    product = world.product(SSD)
    listing_id = asked_about(world)
    world.close(listing_id)
    assert world.queue() == ()

    assert world.answered(listing_id, "same", product).outcome == "linked"


def test_an_answer_whose_link_was_not_written_is_applied_by_the_next_run(world: IdentificationWorld) -> None:
    product = world.product(SSD)
    listing_id = asked_about(world)
    world.writes.failing = "link"

    with pytest.raises(DatabaseDownError):
        world.answer(world.open_item(listing_id), "same", product)

    assert world.seen(listing_id).product_id is None
    assert world.outcome_of(listing_id) == "linked by ANSWER"
    assert world.seen(listing_id).product_id == product


def test_an_answer_judges_only_its_own_listing(world: IdentificationWorld) -> None:
    product = world.product(SSD)
    listing_id, other = asked_about(world), asked_about(world)

    world.answered(listing_id, "same", product)

    assert world.seen(other).product_id is None
    assert world.open_item(other).is_open


def test_an_item_whose_listing_is_gone_from_the_database_is_a_defect(world: IdentificationWorld) -> None:
    orphan = ReviewItem.opened(uuid.uuid7(), JudgedCodes(), (), NOW)
    world.review_items.save(orphan)

    with pytest.raises(ValueError, match="does not exist"):
        world.answer(orphan, "ignore")


@pytest.mark.parametrize("answer", ["same", "different", "new", "ignore"])
@pytest.mark.parametrize("closed_by", ["a run", "another answer"])
def test_an_answer_to_an_item_closed_after_it_was_read_is_refused(
    world: IdentificationWorld, answer: Answer, closed_by: str
) -> None:
    product = world.product(SSD)
    listing_id = asked_about(world, EAN_2)
    item, right = world.open_item(listing_id), ProductId.new()

    def close() -> None:
        if closed_by == "a run":
            world.products.add(Product(right, "Outro", ProductIdentifiers.from_texts((EAN_2,))))
            world.identify()
        else:
            world.answered(listing_id, "ignore")

    world.meanwhile.after("item by id", close)

    result = world.answer(item, answer, product if answer == "same" else None)

    assert world.meanwhile.is_over
    assert result == Err(ReviewItemClosed(item.item_id.value))
    assert [known.name for known in world.products.all()] == ([SSD, "Outro"] if closed_by == "a run" else [SSD])
    assert world.seen(listing_id).product_id == (right if closed_by == "a run" else None)
    assert world.outcome_of(listing_id) == ("linked by EAN" if closed_by == "a run" else "ignored")


def linked_by_an_ean_that_changed(world: IdentificationWorld) -> tuple[UUID, ProductId]:
    """A listing still linked to a product whose EAN it no longer shows, so the next run asks and unlinks."""
    product = world.product(SSD, EAN_1)
    listing_id = world.listing(OTHER_SSD, EAN_1)
    assert world.outcome_of(listing_id) == "linked by EAN"
    world.shows(listing_id, gtin=UNKNOWN_EAN)
    return listing_id, product


@pytest.mark.parametrize("step", ["before the answer is stored", "after the answer is stored"])
@pytest.mark.parametrize(
    ("answer", "outcome"),
    [("same", "linked"), ("different", "unmatched"), ("new", "linked"), ("ignore", "ignored")],
)
def test_a_run_that_unlinks_the_listing_while_it_is_answered_does_not_undo_the_answer(
    world: IdentificationWorld, answer: Answer, outcome: str, step: AnswerStep
) -> None:
    listing_id, product = linked_by_an_ean_that_changed(world)
    world.writes.failing = "decision"
    with pytest.raises(DatabaseDownError):
        world.identify()
    assert world.seen(listing_id).product_id == product  # the question is open, and the link not yet removed
    world.meanwhile.after(step, world.identify)

    entry = world.answered(listing_id, answer, product if answer == "same" else None)

    assert world.meanwhile.is_over
    assert entry.outcome == outcome
    linked = world.seen(listing_id).product_id
    assert entry.product_id == (None if linked is None else linked.value)
    if answer == "same":
        assert linked == product
    elif answer == "new":
        assert linked not in (None, product)
    world.writes.done.clear()
    assert world.identify(listing_id) == (entry,)
    assert world.writes.done == []  # nothing was left for the next run to repair


def test_a_run_that_ends_while_the_answer_to_its_question_is_being_stored_keeps_the_link(
    world: IdentificationWorld,
) -> None:
    listing_id, product = linked_by_an_ean_that_changed(world)
    item_saved, answer_ready = Event(), Event()

    def pause_the_run() -> None:
        item_saved.set()
        assert answer_ready.wait(timeout=10)

    world.meanwhile.after("item", pause_the_run)
    with ThreadPoolExecutor(max_workers=1) as executor:
        run = executor.submit(world.identify)
        try:
            assert item_saved.wait(timeout=10)

            def let_the_run_finish() -> None:
                answer_ready.set()
                [entry] = run.result(timeout=10)
                assert entry.outcome == "doubtful"
                assert world.seen(listing_id).product_id is None

            world.meanwhile.after("before the answer is stored", let_the_run_finish)
            answered = world.answered(listing_id, "same", product)
        finally:
            answer_ready.set()

    assert world.meanwhile.is_over
    assert answered == ListingIdentification(listing_id, "linked", product_id=product.value, basis="ANSWER")
    assert world.seen(listing_id).product_id == product
    world.writes.done.clear()
    assert world.outcome_of(listing_id) == "linked by ANSWER"
    assert world.writes.done == []
