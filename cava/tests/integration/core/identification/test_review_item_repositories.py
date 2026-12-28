"""The same rules over memory and over the database, and what only the database can show."""

import dataclasses
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from cava.app.database import create_database_engine, upgrade_database
from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken, ProductRepository
from cava.core.identification.application.ports.review_item_repository import (
    ReviewItemAlreadyClosedError,
    ReviewItemRepository,
)
from cava.core.identification.domain.match_decision import MatchBasis
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import Gtin, ProductIdentifiers
from cava.core.identification.domain.review_item import (
    AnswerKind,
    JudgedCodes,
    ReviewAnswer,
    ReviewCandidate,
    ReviewItem,
    ReviewItemId,
)
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository, InMemoryReviewItemRepository
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.identification.infrastructure.persistence.sqlite_review_item_repository import (
    SqliteReviewItemRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 27, 8, 0, 30, 123456, tzinfo=BUSINESS_TIME_ZONE)
HOUR = timedelta(hours=1)
EAN, OTHER_EAN = "0730143314442", "4006381333931"
P1, P2, P3 = (ProductId.new() for _ in range(3))
BY_EAN, BY_MPN = ReviewCandidate(P1, MatchBasis.EAN), ReviewCandidate(P2, MatchBasis.MPN)
BY_TEXT, BY_ANSWER = ReviewCandidate(P3, MatchBasis.TEXT, 66), ReviewCandidate(P1, MatchBasis.ANSWER)
IGNORE = ReviewAnswer(AnswerKind.IGNORE)


@dataclass(frozen=True)
class Stores:
    products: ProductRepository
    items: ReviewItemRepository


def fill(stores: Stores) -> Stores:
    for product_id in (P1, P2, P3):
        assert stores.products.add(Product(product_id, "Part")) == Ok(None)
    return stores


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def database(engine: Engine) -> Stores:
    return fill(Stores(SqliteProductRepository(engine), SqliteReviewItemRepository(engine)))


@pytest.fixture(params=["memory", "database"])
def stores(request: pytest.FixtureRequest) -> Stores:
    if request.param == "database":
        found: Stores = request.getfixturevalue("database")
        return found
    products = InMemoryProductRepository()
    return fill(Stores(products, InMemoryReviewItemRepository(products)))


def an_item(
    *candidates: ReviewCandidate, listing_id: UUID | None = None, at: datetime = NOW, codes: JudgedCodes | None = None
) -> ReviewItem:
    return ReviewItem.opened(listing_id or uuid.uuid7(), codes or JudgedCodes(), candidates, at)


@pytest.mark.parametrize("codes", [(None, None), (EAN, None), (None, "100-1b"), (EAN, "100-1b")])
@pytest.mark.parametrize("candidates", [(), (BY_MPN, BY_EAN), (BY_TEXT, BY_ANSWER, BY_MPN)], ids=len)
@pytest.mark.parametrize(
    "close",
    [
        lambda item: item,
        lambda item: item.withdrawn(NOW + HOUR),
        lambda item: item.answered(IGNORE, NOW + HOUR),
        lambda item: item.answered(ReviewAnswer(AnswerKind.DIFFERENT), NOW + HOUR),
        lambda item: item.answered(ReviewAnswer(AnswerKind.SAME, P2), NOW + HOUR),
        lambda item: item.answered(ReviewAnswer(AnswerKind.NEW, P3), NOW + HOUR),
    ],
    ids=["open", "withdrawn", "ignore", "different", "same", "new"],
)
def test_an_item_is_read_back_unchanged(
    stores: Stores,
    codes: tuple[str | None, str | None],
    candidates: tuple[ReviewCandidate, ...],
    close: Callable[[ReviewItem], ReviewItem],
) -> None:
    item = close(an_item(*candidates, codes=JudgedCodes.from_texts(*codes)))
    stores.items.save(item)

    loaded = stores.items.get(item.item_id)

    assert loaded == item
    assert loaded is not None
    assert loaded.opened_at.tzinfo is BUSINESS_TIME_ZONE


def test_an_unknown_id_or_listing_finds_nothing(stores: Stores) -> None:
    stores.items.save(an_item(BY_EAN))

    assert stores.items.get(ReviewItemId.new()) is None
    assert stores.items.open_item_of(uuid.uuid7()) is None
    assert stores.items.latest_answered_of(uuid.uuid7()) is None


def test_an_update_replaces_the_codes_and_every_candidate(stores: Stores) -> None:
    item = an_item(BY_EAN, BY_MPN)
    stores.items.save(item)
    updated = item.updated(JudgedCodes.from_texts(EAN, None), (BY_TEXT,))

    stores.items.save(updated)

    assert stores.items.open_items() == (updated,)
    assert stores.items.listings_awaiting_review_over({P1, P2}) == frozenset()


def test_a_second_open_item_of_a_listing_is_refused(stores: Stores) -> None:
    first = an_item(BY_EAN)
    stores.items.save(first)
    second = an_item(BY_MPN, listing_id=first.listing_id)

    with pytest.raises((IntegrityError, ValueError)):
        stores.items.save(second)
    assert stores.items.open_items() == (first,)

    stores.items.save(first.withdrawn(NOW))
    stores.items.save(second)
    stores.items.save(second.answered(IGNORE, NOW))
    third = an_item(listing_id=first.listing_id)
    stores.items.save(third)
    assert stores.items.open_item_of(first.listing_id) == third


def test_the_latest_answer_counts_and_not_the_latest_item(stores: Stores) -> None:
    listing_id = uuid.uuid7()
    older, newer, withdrawn, still_open = (an_item(listing_id=listing_id) for _ in range(4))
    for item in (
        newer.answered(IGNORE, NOW + 2 * HOUR),
        older.answered(ReviewAnswer(AnswerKind.SAME, P1), NOW + HOUR),
        withdrawn.withdrawn(NOW + 3 * HOUR),
        still_open,
        an_item().answered(IGNORE, NOW + 4 * HOUR),  # of another listing
    ):
        stores.items.save(item)

    found = stores.items.latest_answered_of(listing_id)

    assert found is not None
    assert found.item_id == newer.item_id


def test_answers_of_the_same_second_are_ordered_also_when_one_has_no_fraction(stores: Stores) -> None:
    listing_id, second = uuid.uuid7(), NOW.replace(microsecond=0)
    later, earlier = an_item(listing_id=listing_id), an_item(listing_id=listing_id)
    stores.items.save(later.answered(IGNORE, second + timedelta(microseconds=1)))
    stores.items.save(earlier.answered(IGNORE, second))

    found = stores.items.latest_answered_of(listing_id)

    assert found is not None
    assert found.item_id == later.item_id


def test_open_items_come_oldest_first_then_by_id(stores: Stores) -> None:
    first, second = an_item(BY_EAN), an_item()
    oldest = an_item(at=NOW - HOUR)
    for item in (second, first, oldest, an_item().withdrawn(NOW)):
        stores.items.save(item)

    assert stores.items.open_items() == (oldest, first, second)


def test_the_listings_awaiting_review_over_products(stores: Stores) -> None:
    conflict, by_text, answered, withdrawn, empty = (
        an_item(BY_EAN, BY_MPN),
        an_item(BY_TEXT, BY_MPN),
        an_item(BY_EAN).answered(IGNORE, NOW),
        an_item(BY_EAN).withdrawn(NOW),
        an_item(),
    )
    for item in (conflict, by_text, answered, withdrawn, empty):
        stores.items.save(item)
    over = stores.items.listings_awaiting_review_over

    assert over({P1}) == {conflict.listing_id}
    assert over({P2}) == over({P1, P2, P3}) == {conflict.listing_id, by_text.listing_id}
    assert over({P3}) == {by_text.listing_id}
    assert over({ProductId.new()}) == over(set()) == set()


def test_an_answer_is_stored_with_the_product_it_creates(stores: Stores) -> None:
    item = an_item(BY_TEXT)
    stores.items.save(item)
    product = Product(ProductId.new(), "New", ProductIdentifiers.from_texts((EAN,), "WD", "SN770", "WDS-1"))
    answered = item.answered(ReviewAnswer(AnswerKind.NEW, product.product_id), NOW + HOUR)

    assert stores.items.save_answer(answered, product) == Ok(None)

    assert stores.products.get(product.product_id) == product
    assert stores.items.latest_answered_of(item.listing_id) == answered
    assert stores.items.open_items() == ()


def test_an_answer_without_a_product_is_stored(stores: Stores) -> None:
    item = an_item(BY_TEXT)
    stores.items.save(item)

    assert stores.items.save_answer(item.answered(IGNORE, NOW)) == Ok(None)

    assert stores.items.get(item.item_id) == item.answered(IGNORE, NOW)


def test_a_taken_code_stores_neither_the_product_nor_the_answer(stores: Stores) -> None:
    owner = Product(ProductId.new(), "Owner", ProductIdentifiers.from_texts((EAN,)))
    stores.products.add(owner)
    item = an_item(BY_TEXT)
    stores.items.save(item)
    product = Product(ProductId.new(), "New", ProductIdentifiers.from_texts((OTHER_EAN, EAN), "WD", mpn="WDS-1"))
    answered = item.answered(ReviewAnswer(AnswerKind.NEW, product.product_id), NOW)

    result = stores.items.save_answer(answered, product)

    parsed = Gtin.parse(EAN)
    assert parsed is not None
    assert result == Err(CodeAlreadyTaken(parsed, owner.product_id))
    assert stores.items.get(item.item_id) == item
    assert stores.products.get(product.product_id) is None


CLOSINGS: list[Callable[[ReviewItem], ReviewItem]] = [
    lambda item: item.answered(ReviewAnswer(AnswerKind.SAME, P1), NOW + HOUR),
    lambda item: item.withdrawn(NOW + HOUR),
]


@pytest.mark.parametrize("close", CLOSINGS, ids=["answered", "withdrawn"])
@pytest.mark.parametrize(
    "change",
    [
        lambda item: item.updated(JudgedCodes.from_texts(EAN, None), (BY_MPN,)),
        lambda item: item.withdrawn(NOW + 2 * HOUR),
        lambda item: item.answered(IGNORE, NOW + 2 * HOUR),
    ],
    ids=["update", "withdraw", "answer"],
)
def test_a_closed_item_is_never_saved_over(
    stores: Stores, close: Callable[[ReviewItem], ReviewItem], change: Callable[[ReviewItem], ReviewItem]
) -> None:
    item = an_item(BY_EAN, BY_TEXT)
    stores.items.save(item)
    closed = close(item)
    stores.items.save(closed)

    with pytest.raises(ReviewItemAlreadyClosedError, match=str(item.item_id.value)):
        stores.items.save(change(item))

    assert stores.items.get(item.item_id) == closed
    assert stores.items.open_items() == ()


@pytest.mark.parametrize("close", CLOSINGS, ids=["answered", "withdrawn"])
@pytest.mark.parametrize("creates", [True, False], ids=["with a new product", "without a product"])
def test_an_answer_to_a_closed_item_stores_nothing(
    stores: Stores, close: Callable[[ReviewItem], ReviewItem], creates: bool
) -> None:
    item = an_item(BY_EAN, BY_TEXT)
    stores.items.save(item)
    closed = close(item)
    assert stores.items.save_answer(closed) == Ok(None)
    known = stores.products.all()
    product = Product(ProductId.new(), "New", ProductIdentifiers.from_texts((EAN,), "WD", mpn="WDS-1"))
    answer = ReviewAnswer(AnswerKind.NEW, product.product_id) if creates else IGNORE

    with pytest.raises(ReviewItemAlreadyClosedError):
        stores.items.save_answer(item.answered(answer, NOW + 2 * HOUR), product if creates else None)

    assert stores.items.get(item.item_id) == closed
    assert stores.products.all() == known
    assert stores.products.add(product) == Ok(None)  # its codes are still free


# Only the database


def test_an_answer_that_cannot_be_stored_takes_its_product_back(engine: Engine, database: Stores) -> None:
    item = an_item(BY_TEXT)
    database.items.save(item)
    product = Product(ProductId.new(), "New", ProductIdentifiers.from_texts((EAN,)))
    answered = item.answered(ReviewAnswer(AnswerKind.NEW, product.product_id), NOW)
    broken = dataclasses.replace(answered, candidates=(ReviewCandidate(ProductId.new(), MatchBasis.EAN),))

    with pytest.raises(IntegrityError):  # the last write of the transaction: its candidate does not exist
        database.items.save_answer(broken, product)

    assert database.products.get(product.product_id) is None
    parsed = Gtin.parse(EAN)
    assert parsed is not None
    assert database.products.find_by_gtin(parsed) is None
    assert database.items.get(item.item_id) == item


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO review_items (id, listing_id, status, opened_at) SELECT 'x', listing_id, 'open', '1' "
        "FROM review_items",
        "INSERT INTO review_item_candidates (item_id, product_id, position, reason) SELECT item_id, product_id, 7, "
        "'MPN' FROM review_item_candidates",
        "INSERT INTO review_item_candidates (item_id, product_id, position, reason) SELECT id, 'nobody', 7, 'MPN' "
        "FROM review_items",
        "UPDATE review_items SET answer_product_id = 'nobody'",
    ],
    ids=["second open item", "same candidate twice", "unknown candidate", "unknown answer"],
)
def test_the_database_itself_refuses_what_breaks_a_rule(engine: Engine, database: Stores, statement: str) -> None:
    item = an_item(BY_EAN)
    database.items.save(item)

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(statement))

    assert database.items.open_items() == (item,)


def test_items_and_answers_survive_closing_and_reopening_the_database(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "reopened.db")
    upgrade_database(engine)
    stores = fill(Stores(SqliteProductRepository(engine), SqliteReviewItemRepository(engine)))
    listing_id = uuid.uuid7()
    answered = an_item(BY_TEXT, listing_id=listing_id).answered(ReviewAnswer(AnswerKind.SAME, P3), NOW)
    asked = an_item(BY_ANSWER, BY_MPN, listing_id=listing_id, codes=JudgedCodes.from_texts(EAN, "100-1"))
    for item in (answered, asked):
        stores.items.save(item)
    engine.dispose()

    reopened = create_database_engine(tmp_path / "reopened.db")
    upgrade_database(reopened)
    items = SqliteReviewItemRepository(reopened)

    assert (items.latest_answered_of(listing_id), items.open_item_of(listing_id)) == (answered, asked)
