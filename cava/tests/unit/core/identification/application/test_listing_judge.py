from datetime import timedelta
from uuid import UUID

import pytest

from cava.core.identification.application.commands.identify_product import ListingIdentification
from cava.core.identification.domain.match_decision import Conflict, Doubtful, Ignored, Linked, MatchBasis
from cava.core.identification.domain.review_item import JudgedCodes, ReviewStatus
from cava.core.identification.domain.text_match import TextMatchPolicy
from tests.identification_world import NOW, DatabaseDownError, IdentificationWorld, Read, Write

EAN_1, EAN_2, UNKNOWN_EAN = "0730143314442", "4006381333931", "5901234123457"
HOUR = timedelta(hours=1)
SSD, OTHER_SSD = "WD Black SN770 1TB", "WD Black SN770 2TB NVMe"


@pytest.fixture
def world() -> IdentificationWorld:
    return IdentificationWorld()


def stored(world: IdentificationWorld, listing_id: UUID) -> object:
    decision = world.decisions.get(listing_id)
    return None if decision is None else decision.decision


# R1: text


def test_another_number_opens_one_item_and_links_nothing(world: IdentificationWorld) -> None:
    product = world.product(SSD)
    listing_id = world.listing(OTHER_SSD)

    assert world.outcome_of(listing_id) == "doubtful"

    item = world.open_item(listing_id)
    [candidate] = item.candidates
    assert (candidate.product_id, candidate.reason, candidate.similarity) == (product, MatchBasis.TEXT, 66)
    assert (item.opened_at, item.codes, item.listing_id) == (NOW, JudgedCodes(), listing_id)
    assert stored(world, listing_id) == Doubtful()
    assert world.review_items.open_items() == (item,)


def test_an_equal_text_links(world: IdentificationWorld) -> None:
    product = world.product("SSD WD", brand="WD", model="Black SN770 1TB")
    listing_id = world.listing("SSD WD BLACK SN770 1 TB")

    assert world.outcome_of(listing_id) == "linked by TEXT"

    assert stored(world, listing_id) == Linked(product, MatchBasis.TEXT)
    assert world.review_items.open_items() == ()


def test_text_is_not_used_when_the_codes_match(world: IdentificationWorld) -> None:
    by_text = world.product("SSD WD SN770", brand="WD", model="SN770")
    by_ean = world.product("Something else", EAN_1)
    listing_id = world.listing("SSD WD SN770", EAN_1)

    assert world.outcome_of(listing_id) == "linked by EAN"
    assert world.seen(listing_id).product_id == by_ean != by_text


@pytest.mark.parametrize(("gtin", "mpn"), [(EAN_2, None), (None, "OTHER-9")])
def test_the_same_text_with_another_code_is_asked_about(
    world: IdentificationWorld, gtin: str | None, mpn: str | None
) -> None:
    product = world.product("SSD WD SN770", EAN_1, brand="WD", model="SN770", mpn="WDS-1")
    listing_id = world.listing("SSD WD SN770", gtin, brand="WD", mpn=mpn)

    assert world.outcome_of(listing_id) == "doubtful"
    assert world.reasons(listing_id) == {product: "TEXT"}


def test_a_listing_that_resembles_nothing_is_not_asked_about(world: IdentificationWorld) -> None:
    world.product(SSD)

    assert world.outcome_of(world.listing("Cadeira Gamer Azul")) == "unmatched"
    assert world.review_items.open_items() == ()


def test_the_policy_decides_what_is_close(world: IdentificationWorld) -> None:
    strict = IdentificationWorld(TextMatchPolicy(candidate_from=76))
    for each in (world, strict):
        each.product(SSD)

    assert (world.outcome_of(world.listing(OTHER_SSD)), strict.outcome_of(strict.listing(OTHER_SSD))) == (
        "doubtful",
        "unmatched",
    )


def test_the_products_are_read_once_per_run(world: IdentificationWorld) -> None:
    world.product(SSD)
    for _ in range(4):
        world.listing(OTHER_SSD)

    assert len(world.identify()) == 4
    assert world.products.full_reads == 1


# R2: bundles and kits


@pytest.mark.parametrize("gtin", [None, EAN_1])
@pytest.mark.parametrize("title", ["Ryzen 5 7600 + Placa Mãe B650", "Combo Ryzen 5 7600", "Bundle Ryzen 5 7600"])
def test_a_bundle_is_ignored_also_with_a_known_ean(world: IdentificationWorld, title: str, gtin: str | None) -> None:
    world.product("Ryzen 5 7600", EAN_1, brand="AMD", model="Ryzen 5 7600")
    listing_id = world.listing(title, gtin)

    assert world.outcome_of(listing_id) == "ignored"
    assert stored(world, listing_id) == Ignored()
    assert world.review_items.open_items() == ()


def test_a_product_that_is_a_bundle_itself_is_matched_by_codes_or_text(world: IdentificationWorld) -> None:
    title = "Combo Ryzen 5 7600 B650"
    world.product(title, EAN_1, brand="AMD", model="Combo Ryzen 5 7600 B650")

    assert world.outcome_of(world.listing("Combo especial", EAN_1)) == "linked by EAN"
    assert world.outcome_of(world.listing(f"{title} AMD")) == "linked by TEXT"
    assert world.outcome_of(world.listing("Combo Ryzen 5 7600 X670")) == "doubtful"


def test_only_a_listing_with_the_joining_plus_of_a_bundle_links_to_it_by_text(world: IdentificationWorld) -> None:
    product = world.product("AMD Ryzen 5 7600 + Placa B650", brand="AMD", model="Ryzen 5 7600 Placa B650")
    unmarked, marked = world.listing("AMD Ryzen 5 7600 Placa B650"), world.listing("AMD Ryzen 5 7600 + Placa B650")

    assert world.outcome_of(unmarked) == "doubtful"
    assert world.reasons(unmarked) == {product: "TEXT"}
    assert world.outcome_of(marked) == "linked by TEXT"


def test_a_kit_is_linked_by_codes_and_otherwise_ignored(world: IdentificationWorld) -> None:
    world.product("Corsair Vengeance 2x8GB", EAN_1, brand="Corsair", model="Vengeance 2x8GB")
    title = "Kit Memória Corsair Vengeance 2x8GB"

    assert world.outcome_of(world.listing(title, EAN_1)) == "linked by EAN"
    for gtin in (None, UNKNOWN_EAN, "0730143314443"):
        assert world.outcome_of(world.listing(title, gtin)) == "ignored"
    assert world.review_items.open_items() == ()

    world.product("Kit Memória Corsair Vengeance 2x8GB", brand="Corsair", model="Vengeance 2x8GB")
    assert world.outcome_of(world.listing(title)) == "linked by TEXT"


@pytest.mark.parametrize("title", ["Fonte Corsair RM750 80 + Gold", "WD SN850X+"])
def test_a_plus_that_joins_nothing_is_no_bundle(world: IdentificationWorld, title: str) -> None:
    world.product("Part", EAN_1)

    assert world.outcome_of(world.listing(title, EAN_1)) == "linked by EAN"
    assert world.outcome_of(world.listing(title)) == "unmatched"


# R3: review items


def test_a_conflict_opens_an_item_with_both_products_and_removes_the_link(world: IdentificationWorld) -> None:
    one, two = world.product("One", EAN_1), world.product("Two", brand="AMD", mpn="100-1")
    listing_id = world.listing("Part", EAN_1)
    assert world.outcome_of(listing_id) == "linked by EAN"

    world.shows(listing_id, brand="AMD", mpn="100-1")

    assert world.outcome_of(listing_id) == "conflict"
    assert stored(world, listing_id) == Conflict(one, two)
    assert world.reasons(listing_id) == {one: "EAN", two: "MPN"}
    assert world.open_item(listing_id).codes == JudgedCodes.from_texts(EAN_1, "1001")


def test_a_second_run_with_nothing_changed_writes_nothing(world: IdentificationWorld) -> None:
    world.product(SSD, EAN_1)
    world.product("Two", brand="AMD", mpn="100-1")
    world.listing(OTHER_SSD)
    world.listing("Part", EAN_1, brand="AMD", mpn="100-1")
    world.listing("Ryzen + B650")
    world.listing("Cadeira")
    world.listing("Part", EAN_1)
    first, items = world.identify(), world.review_items.open_items()
    assert [entry.outcome for entry in first] == ["doubtful", "conflict", "ignored", "unmatched", "linked"]
    assert len(items) == 2
    world.writes.done.clear()
    world.clock.advance(HOUR)

    assert world.identify() == first

    assert world.writes.done == []
    assert world.review_items.open_items() == items


def test_new_candidates_update_the_same_item(world: IdentificationWorld) -> None:
    first = world.product(SSD)
    listing_id = world.listing(OTHER_SSD)
    world.identify()
    before = world.open_item(listing_id)
    world.clock.advance(HOUR)

    second = world.product("WD Black SN770 500GB")
    world.identify()

    after = world.open_item(listing_id)
    assert (after.item_id, after.opened_at) == (before.item_id, NOW)
    assert [candidate.product_id for candidate in after.candidates] == [first, second]
    assert world.review_items.open_items() == (after,)


def test_a_question_that_a_new_product_settles_is_withdrawn(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = world.listing(OTHER_SSD, EAN_2)
    assert world.outcome_of(listing_id) == "doubtful"
    item = world.open_item(listing_id)
    world.clock.advance(HOUR)

    world.product("SSD WD", EAN_2)

    assert world.outcome_of(listing_id) == "linked by EAN"
    assert world.review_items.open_item_of(listing_id) is None
    withdrawn = world.review_items.get(item.item_id)
    assert withdrawn is not None
    assert (withdrawn.status, withdrawn.closed_at) == (ReviewStatus.WITHDRAWN, NOW + HOUR)
    assert world.review_items.latest_answered_of(listing_id) is None


# R5: remembered answers


def test_a_confirmed_product_stays_in_later_runs(world: IdentificationWorld) -> None:
    product = world.product(SSD)
    listing_id = world.listing(OTHER_SSD)
    world.identify()
    world.answered(listing_id, "same", product)
    world.writes.done.clear()

    for _ in range(2):
        world.clock.advance(HOUR)
        assert world.outcome_of(listing_id) == "linked by ANSWER"

    assert world.writes.done == []
    assert world.review_items.open_items() == ()


def confirmed_without_codes(world: IdentificationWorld) -> UUID:
    """A listing without codes that a person confirmed as the SSD."""
    product = world.product(SSD, EAN_1)
    listing_id = world.listing(OTHER_SSD)
    world.identify()
    world.answered(listing_id, "same", product)
    return listing_id


def test_a_code_of_another_product_asks_again(world: IdentificationWorld) -> None:
    listing_id = confirmed_without_codes(world)
    one, two = world.seen(listing_id).product_id, world.product("Two", EAN_2)
    assert one is not None

    world.shows(listing_id, gtin=EAN_2)

    assert world.outcome_of(listing_id) == "doubtful"
    assert world.reasons(listing_id) == {one: "ANSWER", two: "EAN"}


def test_a_code_of_the_same_product_asks_nothing(world: IdentificationWorld) -> None:
    listing_id = confirmed_without_codes(world)

    world.shows(listing_id, gtin=EAN_1)

    assert world.outcome_of(listing_id) == "linked by EAN"
    assert world.review_items.open_items() == ()


def test_an_unknown_new_code_asks_again(world: IdentificationWorld) -> None:
    listing_id = confirmed_without_codes(world)
    one = world.seen(listing_id).product_id
    assert one is not None

    world.shows(listing_id, gtin=UNKNOWN_EAN, title="Outro")

    assert world.outcome_of(listing_id) == "doubtful"
    assert world.reasons(listing_id) == {one: "ANSWER"}


def test_a_listing_that_became_a_bundle_and_has_another_code_is_ignored(world: IdentificationWorld) -> None:
    listing_id = confirmed_without_codes(world)

    world.shows(listing_id, title="SSD + Cooler", gtin=EAN_1)

    assert world.outcome_of(listing_id) == "ignored"
    assert world.review_items.open_items() == ()


@pytest.mark.parametrize(
    "change",
    [
        {"title": "Outro + título"},
        {"brand": "Western Digital", "model": "Outro"},
        {"gtin": "730143314442"},
        {"gtin": None, "mpn": None},
        {"gtin": "0730143314443"},
        {"mpn": "wds 1"},
    ],
    ids=str,
)
def test_what_is_no_change_of_codes_asks_nothing(world: IdentificationWorld, change: dict[str, str | None]) -> None:
    one, _ = world.product("One", EAN_1), world.product("Two", brand="WD", mpn="WDS-1")
    listing_id = world.listing("SSD", EAN_1, brand="WD", mpn="WDS-1")
    assert world.outcome_of(listing_id) == "conflict"
    world.answered(listing_id, "same", one)

    world.shows(listing_id, **change)

    assert world.outcome_of(listing_id) == "linked by ANSWER"
    assert world.review_items.open_items() == ()


@pytest.mark.parametrize("answer", ["different", "ignore"])
@pytest.mark.parametrize("gtin", [EAN_2, UNKNOWN_EAN])
def test_a_changed_code_asks_again_after_different_or_ignore(
    world: IdentificationWorld, answer: str, gtin: str
) -> None:
    world.product(SSD)
    two = world.product("Two", EAN_2)
    listing_id = world.listing(OTHER_SSD)
    world.identify()
    first = world.open_item(listing_id)
    world.answered(listing_id, "different" if answer == "different" else "ignore")
    world.shows(listing_id, gtin=gtin, title="Outro")

    assert world.outcome_of(listing_id) == "doubtful"

    assert world.open_item(listing_id).item_id != first.item_id
    assert world.reasons(listing_id) == ({two: "EAN"} if gtin == EAN_2 else {})


def test_an_item_without_candidates_can_still_be_answered(world: IdentificationWorld) -> None:
    world.product(SSD)
    listing_id = world.listing(OTHER_SSD)
    world.identify()
    world.answered(listing_id, "ignore")
    world.shows(listing_id, gtin=UNKNOWN_EAN, title="Outro")
    world.identify()

    assert world.answered(listing_id, "new").outcome == "linked"


def test_codes_that_go_back_bring_the_first_answer_back(world: IdentificationWorld) -> None:
    one, two = world.product("One", EAN_1), world.product("Two", EAN_2, brand="WD", mpn="WDS-1")
    listing_id = world.listing("SSD", EAN_1, brand="WD", mpn="WDS-1")
    world.identify()
    world.answered(listing_id, "same", one)
    world.shows(listing_id, gtin=EAN_2)
    assert world.outcome_of(listing_id) == "doubtful"
    second = world.open_item(listing_id)
    assert world.reasons(listing_id) == {one: "ANSWER", two: "EAN"}

    world.shows(listing_id, gtin=EAN_1)

    assert world.outcome_of(listing_id) == "linked by ANSWER"
    assert world.seen(listing_id).product_id == one
    withdrawn = world.review_items.get(second.item_id)
    assert withdrawn is not None
    assert withdrawn.status is ReviewStatus.WITHDRAWN


def test_the_latest_answer_is_the_one_that_counts(world: IdentificationWorld) -> None:
    listing_id = confirmed_without_codes(world)
    two = world.product("Two", EAN_2)
    world.shows(listing_id, gtin=EAN_2)
    world.identify()
    world.clock.advance(HOUR)

    world.answered(listing_id, "same", two)

    assert world.outcome_of(listing_id) == "linked by ANSWER"
    assert world.seen(listing_id).product_id == two


def test_a_known_code_that_changes_again_while_the_item_is_open_updates_it(world: IdentificationWorld) -> None:
    listing_id = confirmed_without_codes(world)
    one, two = world.seen(listing_id).product_id, world.product("Two", EAN_2)
    assert one is not None
    world.shows(listing_id, gtin=UNKNOWN_EAN)
    world.identify()
    item = world.open_item(listing_id)

    world.shows(listing_id, gtin=EAN_2)
    world.identify()

    assert world.open_item(listing_id).item_id == item.item_id
    assert world.open_item(listing_id).codes == JudgedCodes.from_texts(EAN_2, None)
    assert world.reasons(listing_id) == {one: "ANSWER", two: "EAN"}


# Interrupted runs


@pytest.mark.parametrize("failing", ["item", "decision", "link"])
@pytest.mark.parametrize("closing", [False, True], ids=["opening an item", "withdrawing it"])
def test_whatever_an_interrupted_run_left_is_repaired_by_the_next(
    world: IdentificationWorld, failing: Write, closing: bool
) -> None:
    one = world.product("One", EAN_1)
    listing_id = world.listing(OTHER_SSD, EAN_1)
    world.identify()
    world.product(SSD)
    if closing:
        world.shows(listing_id, gtin=UNKNOWN_EAN)
        world.identify()
        world.shows(listing_id, gtin=EAN_1)
    else:
        world.shows(listing_id, gtin=UNKNOWN_EAN)
    world.writes.done.clear()
    world.writes.failing = failing
    order: list[Write] = ["item", "decision", "link"]

    with pytest.raises(DatabaseDownError):
        world.identify()
    done = order.index(failing)
    assert world.writes.done == order[:done]
    world.writes.done.clear()

    assert world.outcome_of(listing_id) == ("linked by EAN" if closing else "doubtful")

    assert world.writes.done == order[done:]
    assert world.seen(listing_id).product_id == (one if closing else None)
    assert (world.review_items.open_item_of(listing_id) is None) == closing


# An answer given during a run


@pytest.mark.parametrize("read", ["open item", "latest answer"])
@pytest.mark.parametrize("question", ["unchanged", "with another candidate", "settled by a new product"])
def test_an_answer_given_while_the_listing_is_judged_counts(
    world: IdentificationWorld, read: Read, question: str
) -> None:
    product = world.product(SSD)
    listing_id = world.listing(OTHER_SSD, EAN_2)
    world.identify()
    if question == "with another candidate":
        world.product("WD Black SN770 500GB")
    elif question == "settled by a new product":
        world.product("Outro", EAN_2)
    world.meanwhile.after(read, lambda: world.answered(listing_id, "same", product))

    [entry] = world.identify()

    assert world.meanwhile.is_over
    assert world.seen(listing_id).product_id == product
    assert world.review_items.open_items() == ()
    assert stored(world, listing_id) == Linked(product, MatchBasis.ANSWER)
    assert entry == ListingIdentification(listing_id, "linked", product_id=product.value, basis="ANSWER")


@pytest.mark.parametrize("write", ["item", "decision"])
def test_an_answer_given_between_the_writes_of_a_run_keeps_its_link(world: IdentificationWorld, write: Write) -> None:
    world.product("One", EAN_1)
    product = world.product(SSD)
    listing_id = world.listing(OTHER_SSD, EAN_1)
    assert world.outcome_of(listing_id) == "linked by EAN"
    world.shows(listing_id, gtin=UNKNOWN_EAN)
    world.meanwhile.after(write, lambda: world.answered(listing_id, "same", product))

    world.identify()

    assert world.meanwhile.is_over
    assert world.seen(listing_id).product_id == product
    assert stored(world, listing_id) == Linked(product, MatchBasis.ANSWER)


def test_an_answer_for_codes_newer_than_the_ones_being_judged_counts(world: IdentificationWorld) -> None:
    product = world.product(SSD)
    listing_id = world.listing(OTHER_SSD, UNKNOWN_EAN)
    world.identify()

    def collect_and_answer() -> None:
        world.shows(listing_id, gtin=EAN_2)
        world.identify()
        world.answered(listing_id, "same", product)

    world.meanwhile.after("open item", collect_and_answer)

    [entry] = world.identify()

    assert world.meanwhile.is_over
    assert (entry.outcome, entry.basis) == ("linked", "ANSWER")
    assert world.seen(listing_id).product_id == product
    assert world.review_items.open_items() == ()
