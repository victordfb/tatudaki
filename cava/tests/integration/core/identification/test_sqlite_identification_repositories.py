import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from cava.app.database import create_database_engine, upgrade_database
from cava.core.identification.application.ports.match_decision_repository import StoredMatchDecision
from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.domain.match_decision import Conflict, Linked, MatchBasis, MatchDecision, Unmatched
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import BrandedMpn, BrandModel, Gtin, ProductIdentifiers
from cava.core.identification.infrastructure.persistence.sqlite_match_decision_repository import (
    SqliteMatchDecisionRepository,
)
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 27, 8, 0, 30, 123456, tzinfo=BUSINESS_TIME_ZONE)
EAN, OTHER_EAN = Gtin("00730143314442"), Gtin("04006381333931")


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def products(engine: Engine) -> SqliteProductRepository:
    return SqliteProductRepository(engine)


@pytest.fixture
def decisions(engine: Engine) -> SqliteMatchDecisionRepository:
    return SqliteMatchDecisionRepository(engine)


def a_product(
    *gtins: str, brand: str | None = None, model: str | None = None, mpn: str | None = None, name: str = "Part"
) -> Product:
    return Product(ProductId.new(), name, ProductIdentifiers.from_texts(gtins, brand, model, mpn))


def an_mpn(brand: str, mpn: str) -> BrandedMpn:
    parsed = BrandedMpn.parse(brand, mpn)
    assert parsed is not None
    return parsed


def rows_in(engine: Engine, table: str) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())


# Products


@pytest.mark.parametrize(
    "product",
    [
        a_product(name="Só o nome"),
        a_product(EAN.value),
        a_product(EAN.value, OTHER_EAN.value, brand="AMD", model="Ryzen 5 7600", mpn="100-100001015BOX"),
        a_product(brand="AMD", mpn="100-1"),
        a_product(brand="AMD", model="Ryzen 5 7600"),
    ],
)
def test_a_product_is_read_back_unchanged(products: SqliteProductRepository, product: Product) -> None:
    assert products.add(product) == Ok(None)

    assert products.get(product.product_id) == product


def test_the_texts_are_stored_as_given(products: SqliteProductRepository) -> None:
    product = a_product(brand="amd", model="Ryzen 5-7600", mpn="100-100001015box")
    products.add(product)

    loaded = products.get(product.product_id)

    assert loaded is not None
    assert loaded.identifiers.mpn is not None
    assert loaded.identifiers.model is not None
    assert (loaded.identifiers.mpn.brand.text, loaded.identifiers.mpn.mpn.text) == ("amd", "100-100001015box")
    assert loaded.identifiers.model.model.text == "Ryzen 5-7600"


def test_the_keys_are_stored_only_with_an_mpn(engine: Engine, products: SqliteProductRepository) -> None:
    products.add(a_product(brand="amd", model="Ryzen", name="model only"))
    products.add(a_product(brand="amd", mpn="100-1b", name="with MPN"))

    with engine.connect() as connection:
        rows = connection.execute(text("SELECT name, brand, brand_key, mpn_key FROM products ORDER BY name")).all()

    assert [tuple(row) for row in rows] == [("model only", "amd", None, None), ("with MPN", "amd", "AMD", "1001B")]


def test_a_product_is_found_by_each_of_its_codes(products: SqliteProductRepository) -> None:
    product, other = a_product(EAN.value, OTHER_EAN.value, brand="AMD", mpn="100-1"), a_product(name="Other")
    products.add(other)
    products.add(product)

    assert products.find_by_gtin(EAN) == products.find_by_gtin(OTHER_EAN) == product
    assert products.find_by_mpn(an_mpn("amd", "10 01")) == product


def test_unknown_codes_and_ids_find_nothing(products: SqliteProductRepository) -> None:
    products.add(a_product(EAN.value, brand="AMD", model="100-1"))

    assert products.get(ProductId.new()) is None
    assert products.find_by_gtin(OTHER_EAN) is None
    assert products.find_by_mpn(an_mpn("AMD", "100-1")) is None  # a model is not an MPN


def test_a_taken_gtin_is_an_error_and_nothing_is_stored(engine: Engine, products: SqliteProductRepository) -> None:
    owner = a_product(EAN.value)
    products.add(owner)
    second = a_product(OTHER_EAN.value, "730143314442", brand="AMD", mpn="100-1")

    result = products.add(second)

    assert result == Err(CodeAlreadyTaken(EAN, owner.product_id))
    assert isinstance(result, Err)
    assert result.error.message == f"GTIN 00730143314442 already belongs to product {owner.product_id.value}"
    assert products.get(second.product_id) is None
    assert (rows_in(engine, "products"), rows_in(engine, "product_gtins")) == (1, 1)


def test_a_taken_mpn_is_an_error_also_when_written_differently(
    engine: Engine, products: SqliteProductRepository
) -> None:
    owner = a_product(brand="AMD", mpn="100-100001015BOX")
    products.add(owner)

    result = products.add(a_product(OTHER_EAN.value, brand="amd", mpn="100100001015box"))

    assert result == Err(CodeAlreadyTaken(an_mpn("AMD", "100-100001015BOX"), owner.product_id))
    assert isinstance(result, Err)
    assert result.error.message == f"MPN amd 100100001015box already belongs to product {owner.product_id.value}"
    assert (rows_in(engine, "products"), rows_in(engine, "product_gtins")) == (1, 0)


def test_the_same_mpn_under_another_brand_is_accepted(products: SqliteProductRepository) -> None:
    amd, intel = a_product(brand="AMD", mpn="100-1"), a_product(brand="Intel", mpn="100-1")

    assert products.add(amd) == products.add(intel) == Ok(None)
    assert products.find_by_mpn(an_mpn("Intel", "1001")) == intel


def test_products_with_the_same_model_or_no_codes_never_clash(products: SqliteProductRepository) -> None:
    for product in (a_product(), a_product(), *(a_product(brand="AMD", model="Ryzen") for _ in range(2))):
        assert products.add(product) == Ok(None)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO products (id, name, brand, mpn, brand_key, mpn_key) VALUES ('x', 'X', 'a', '1', 'AMD', '1001')",
        "INSERT INTO product_gtins (gtin, product_id) SELECT '00730143314442', id FROM products WHERE name = 'Second'",
        "INSERT INTO product_gtins (gtin, product_id) VALUES ('04006381333931', 'nobody')",
    ],
)
def test_the_database_itself_refuses_a_duplicate_or_an_orphan(
    engine: Engine, products: SqliteProductRepository, statement: str
) -> None:
    owner = a_product(EAN.value, brand="AMD", mpn="100-1")
    products.add(owner)
    products.add(a_product(name="Second"))

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(statement))

    assert products.find_by_gtin(EAN) == products.find_by_mpn(an_mpn("AMD", "1001")) == owner


# Decisions


def test_every_decision_is_replaced_whole(
    products: SqliteProductRepository, decisions: SqliteMatchDecisionRepository, engine: Engine
) -> None:
    one, two, listing_id = a_product(), a_product(), uuid.uuid7()
    products.add(one)
    products.add(two)
    linked = Linked(one.product_id, MatchBasis.MPN)
    conflict = Conflict(two.product_id, one.product_id)
    each: tuple[MatchDecision, ...] = (linked, conflict, Unmatched(), conflict, linked, Unmatched(), linked)
    assert decisions.get(listing_id) is None

    for hour, decision in enumerate(each):
        decisions.save(listing_id, decision, NOW + timedelta(hours=hour))
        assert decisions.get(listing_id) == StoredMatchDecision(decision, NOW + timedelta(hours=hour))
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT basis, product_id, gtin_product_id, mpn_product_id FROM match_decisions")
            ).one()
        filled = {Linked: 2, Conflict: 2, Unmatched: 0}[type(decision)]
        assert sum(value is not None for value in row) == filled


def test_the_listings_in_conflict_over_a_product_name_it_by_either_code(
    products: SqliteProductRepository, decisions: SqliteMatchDecisionRepository
) -> None:
    stored = [a_product(name=name) for name in ("One", "Two", "Three")]
    for product in stored:
        products.add(product)
    one, two, three = (product.product_id for product in stored)
    by_gtin, by_mpn, solved, linked, unmatched = (uuid.uuid7() for _ in range(5))
    decisions.save(by_gtin, Conflict(one, two), NOW)
    decisions.save(by_mpn, Conflict(three, one), NOW)
    decisions.save(solved, Conflict(one, two), NOW)
    decisions.save(solved, Linked(one, MatchBasis.EAN), NOW)
    decisions.save(linked, Linked(one, MatchBasis.EAN), NOW)
    decisions.save(unmatched, Unmatched(), NOW)

    assert decisions.listings_in_conflict_over({one}) == {by_gtin, by_mpn}
    assert decisions.listings_in_conflict_over({two}) == {by_gtin}
    assert decisions.listings_in_conflict_over({one, two, three}) == {by_gtin, by_mpn}
    assert decisions.listings_in_conflict_over({ProductId.new()}) == set()
    assert decisions.listings_in_conflict_over(set()) == set()


def test_a_decision_needs_a_stored_product(decisions: SqliteMatchDecisionRepository) -> None:
    with pytest.raises(IntegrityError):
        decisions.save(uuid.uuid7(), Linked(ProductId.new(), MatchBasis.EAN), NOW)


def test_an_unknown_stored_outcome_is_an_error(engine: Engine, decisions: SqliteMatchDecisionRepository) -> None:
    listing_id = uuid.uuid7()
    decisions.save(listing_id, Unmatched(), NOW)
    with engine.begin() as connection:
        connection.execute(text("UPDATE match_decisions SET outcome = 'maybe'"))

    with pytest.raises(ValueError, match="maybe"):
        decisions.get(listing_id)


def test_products_and_decisions_survive_closing_and_reopening_the_database(tmp_path: Path) -> None:
    engine = create_database_engine(tmp_path / "reopened.db")
    upgrade_database(engine)
    one = a_product(EAN.value, OTHER_EAN.value, brand="AMD", model="Ryzen", mpn="100-1")
    two = a_product(name="Two")
    stored: dict[uuid.UUID, MatchDecision] = {
        uuid.uuid7(): Linked(one.product_id, MatchBasis.EAN),
        uuid.uuid7(): Conflict(one.product_id, two.product_id),
        uuid.uuid7(): Unmatched(),
    }
    for product in (one, two):
        SqliteProductRepository(engine).add(product)
    for listing_id, decision in stored.items():
        SqliteMatchDecisionRepository(engine).save(listing_id, decision, NOW)
    engine.dispose()

    reopened = create_database_engine(tmp_path / "reopened.db")
    upgrade_database(reopened)

    assert [SqliteProductRepository(reopened).get(each.product_id) for each in (one, two)] == [one, two]
    for listing_id, decision in stored.items():
        loaded = SqliteMatchDecisionRepository(reopened).get(listing_id)
        assert loaded == StoredMatchDecision(decision, NOW)
        assert loaded is not None
        assert loaded.decided_at.tzinfo is BUSINESS_TIME_ZONE


def a_model_product(brand: str, model: str, *gtins: str) -> Product:
    return Product(ProductId.new(), f"{brand} {model}", ProductIdentifiers.from_texts(gtins, brand, model))


def test_every_product_of_a_brand_and_model_is_found_oldest_first(products: SqliteProductRepository) -> None:
    model = BrandModel.parse("asus", "rtx-4070 super.dual")
    assert model is not None
    first, second = (a_model_product("Asus", "RTX 4070 Super Dual", ean) for ean in (EAN.value, OTHER_EAN.value))
    assert products.find_by_model(model) == ()

    for product in (
        second,
        a_model_product("Asus", "RTX 4070 Super"),
        a_model_product("Galax", "RTX 4070 Super Dual"),
        a_product(brand="Asus", mpn="RTX 4070 Super Dual"),
        first,
    ):
        assert products.add(product) == Ok(None)

    assert products.find_by_model(model) == (first, second)
