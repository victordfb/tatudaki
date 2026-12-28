import uuid
from uuid import UUID

import pytest

from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.domain.product_text import ProductText
from cava.core.identification.domain.review_item import JudgedCodes
from cava.core.identification.domain.text_match import (
    KnownProduct,
    ListingText,
    TextCandidate,
    TextMatch,
    TextMatchPolicy,
    match_by_text,
    similarity_of,
)

EAN_1, EAN_2 = "0730143314442", "4006381333931"
LONG = "Placa Video Gamer Grafica Dedicada Desktop Computador Nova Lacrada Garantia Nacional Original Pronta Entrega"
LETTERS = [
    "Alpha",
    "Bravo",
    "Charlie",
    "Delta",
    "Echo",
    "Foxtrot",
    "Golf",
    "Hotel",
    "India",
    "Juliett",
    "Kilo",
    "Lima",
    "Mike",
]


def a_product(
    name: str,
    brand: str | None = None,
    model: str | None = None,
    *gtins: str,
    mpn: str | None = None,
    number: int | None = None,
) -> Product:
    product_id = ProductId.new() if number is None else ProductId(UUID(int=number))
    return Product(product_id, name, ProductIdentifiers.from_texts(gtins, brand, model, mpn))


def matched(
    title: str,
    *products: Product,
    brand: str | None = None,
    model: str | None = None,
    gtin: str | None = None,
    mpn: str | None = None,
    policy: TextMatchPolicy | None = None,
) -> TextMatch:
    listing = ListingText.of(title, brand, model, JudgedCodes.from_texts(gtin, mpn))
    return match_by_text(listing, [KnownProduct.of(product) for product in products], policy or TextMatchPolicy())


def linked_to(match: TextMatch) -> ProductId | None:
    return None if match.linked is None else match.linked.product_id


def candidates_of(match: TextMatch) -> list[ProductId]:
    return [candidate.product_id for candidate in match.candidates]


def test_another_number_is_a_question_and_no_link() -> None:
    product = a_product("WD Black SN770 1TB", "WD", "Black SN770 1TB")

    assert matched("WD Black SN770 2TB NVMe", product) == TextMatch(None, (TextCandidate(product.product_id, 66),))


@pytest.mark.parametrize("name", ["SSD WD", "WD Black SN770 1TB"])
def test_the_same_brand_and_model_link_however_they_are_written(name: str) -> None:
    product = a_product(name, "WD", "Black SN770 1TB")
    title = "WD BLACK SN770 1 TB" if "SSD" not in name else "ssd 1 TB sn770 black Wd"

    match = matched(title, product)

    assert match.linked == TextCandidate(product.product_id, 100)
    assert candidates_of(match) == [product.product_id]


def test_the_brand_and_model_fields_of_a_listing_count_as_its_text() -> None:
    product = a_product("SSD", "WD", "Black SN770 1TB")

    assert linked_to(matched("SSD 1TB", product, brand="wd", model="Black SN770")) == product.product_id


@pytest.mark.parametrize(
    ("known", "shown"),
    [
        ("RTX 4070", "RTX 4070S"),
        ("RTX 4070", "RTX 4070 Super"),
        ("RTX 4070", "RTX 4070 Ti"),
        ("SN850X", "SN850X+"),
        ("RX 7900 XT", "RX 7900 XTX"),
        ("Cooler", "Cooler Pro"),
        ("Fonte 750W", "Fonte 850W"),
    ],
)
def test_another_number_or_variant_never_links_in_either_direction_however_long_the_title(
    known: str, shown: str
) -> None:
    for one, other in ((known, shown), (shown, known)):
        product = a_product(f"{one} {LONG}", "Galax", one)
        match = matched(f"Galax {other} {LONG}", product)

        assert match.linked is None
        assert candidates_of(match) == [product.product_id]
        assert match.candidates[0].similarity > 90


@pytest.mark.parametrize("extra", ["Super", "12GB"])
def test_a_variant_or_number_only_in_the_name_of_the_product_prevents_the_link(extra: str) -> None:
    product = a_product(f"RTX 4070 {extra} {LONG}", "Galax", "RTX 4070")

    match = matched(f"Galax RTX 4070 {LONG}", product)

    assert match.linked is None
    assert match.candidates[0].similarity > 90


def test_an_extra_number_of_the_listing_alone_prevents_the_link() -> None:
    product = a_product(f"RTX 4070 {LONG}", "Galax", "RTX 4070")

    match = matched(f"Galax RTX 4070 12GB {LONG}", product)

    assert match.linked is None
    assert match.candidates[0].similarity > 90


def common_words(shared: int, only_listing: int, only_product: int) -> tuple[str, Product]:
    """Texts with letters only, so that nothing but the similarity decides."""
    common = " ".join(LETTERS[:shared])
    title = " ".join([common, *(f"Um{'x' * n}" for n in range(1, only_listing + 1))])
    name = " ".join([common, *(f"Dois{'x' * n}" for n in range(1, only_product + 1))])
    return title, a_product(name, LETTERS[0], LETTERS[1])


@pytest.mark.parametrize(
    ("shared", "only_listing", "only_product", "similarity", "links"),
    [(9, 1, 1, 90, False), (10, 1, 1, 90, False), (11, 1, 1, 91, True), (13, 0, 0, 100, True)],
    ids=["exactly 90", "90.9", "91", "100"],
)
def test_text_links_only_above_the_limit(
    shared: int, only_listing: int, only_product: int, similarity: int, links: bool
) -> None:
    title, product = common_words(shared, only_listing, only_product)

    match = matched(title, product)

    assert match.candidates == (TextCandidate(product.product_id, similarity),)
    assert linked_to(match) == (product.product_id if links else None)


def test_the_limits_can_be_changed() -> None:
    title, product = common_words(9, 1, 1)
    assert linked_to(matched(title, product, policy=TextMatchPolicy(auto_confirm_above=89))) == product.product_id
    assert linked_to(matched(title, product, policy=TextMatchPolicy(auto_confirm_above=100))) is None

    title, product = common_words(3, 2, 2)  # 60% of the shorter text
    assert matched(title, product) == TextMatch()
    assert len(matched(title, product, policy=TextMatchPolicy(candidate_from=60)).candidates) == 1
    assert matched(title, product, policy=TextMatchPolicy(candidate_from=61)) == TextMatch()


@pytest.mark.parametrize("identifiers", [(None, None), ("WD", None), (None, "SN770 1TB")])
def test_a_product_without_brand_and_model_is_only_asked_about(identifiers: tuple[str | None, str | None]) -> None:
    product = a_product("WD SN770 1TB", *identifiers)

    match = matched("WD SN770 1TB", product)

    assert match == TextMatch(None, (TextCandidate(product.product_id, 100),))


def test_a_brand_known_only_through_the_mpn_is_not_enough() -> None:
    product = a_product("WD SN770 1TB", "WD", mpn="WDS100T3X0E")

    assert matched("WD SN770 1TB", product).linked is None


def test_every_word_of_the_brand_and_model_must_be_in_the_listing() -> None:
    product = a_product(f"RTX 4070 {LONG}", "Galax", "RTX 4070")

    match = matched(f"RTX 4070 {LONG}", product)

    assert match.linked is None
    assert match.candidates[0].similarity > 90


def test_two_products_that_pass_are_both_asked_about() -> None:
    one, two = (a_product("WD SN770 1TB", "WD", "SN770 1TB", number=number) for number in (1, 2))

    match = matched("WD SN770 1TB", two, one)

    assert match.linked is None
    assert candidates_of(match) == [one.product_id, two.product_id]


def test_a_product_that_is_only_close_does_not_prevent_the_link() -> None:
    right, other = a_product("SSD", "WD", "SN770 1TB"), a_product("SSD", "WD", "SN770 2TB")

    match = matched("SSD WD SN770 1TB", other, right)

    assert linked_to(match) == right.product_id
    assert candidates_of(match) == [right.product_id, other.product_id]


@pytest.mark.parametrize(
    ("gtin", "mpn", "links"),
    [
        (EAN_2, None, False),
        (None, "OTHER-1", False),
        (EAN_1, "OTHER-1", False),
        (EAN_2, "WDS-1", False),
        (EAN_1, None, True),
        (None, "wds1", True),
        ("730143314442", "WDS-1", True),
        (None, None, True),
        ("0730143314443", None, True),  # an invalid EAN says nothing
    ],
)
def test_codes_that_contradict_the_text_prevent_the_link(gtin: str | None, mpn: str | None, links: bool) -> None:
    product = a_product("SSD WD SN770 1TB", "WD", "SN770 1TB", EAN_1, mpn="WDS-1")

    match = matched("SSD WD SN770 1TB", product, gtin=gtin, mpn=mpn)

    assert linked_to(match) == (product.product_id if links else None)
    assert candidates_of(match) == [product.product_id]


def test_codes_that_only_one_side_has_contradict_nothing() -> None:
    product = a_product("SSD WD SN770 1TB", "WD", "SN770 1TB")

    assert linked_to(matched("SSD WD SN770 1TB", product, gtin=EAN_1, mpn="X-1")) == product.product_id


def test_one_common_gtin_among_several_is_enough() -> None:
    product = a_product("SSD WD SN770 1TB", "WD", "SN770 1TB", EAN_1, EAN_2)

    assert linked_to(matched("SSD WD SN770 1TB", product, gtin=EAN_2)) == product.product_id


@pytest.mark.parametrize(
    ("title", "similarity"),
    [
        ("Galax RTX 4070S", None),
        ("Cadeira Gamer Azul", None),
        ("Processador AMD Ryzen 7 7700", None),  # 50% of the shorter text
        ("", None),
        ("AMD Ryzen 5 7600X", 75),
        ("Processador AMD Ryzen 5 7600 3.8GHz 5.1GHz Turbo AM5 6 Núcleos 12 Threads", 47),
    ],
)
def test_only_a_close_product_is_a_candidate(title: str, similarity: int | None) -> None:
    product = a_product("AMD Ryzen 5 7600", "AMD", "Ryzen 5 7600")

    match = matched(title, product)

    assert match.linked is None
    assert [candidate.similarity for candidate in match.candidates] == ([] if similarity is None else [similarity])


def test_the_shared_words_are_measured_on_the_shorter_text_at_exactly_the_limit() -> None:
    fifty = [f"P{'a' * n}" for n in range(1, 51)]
    product = a_product(" ".join(fifty))
    others = [f"L{'b' * n}" for n in range(1, 51)]

    def close(shared: int, size: int) -> bool:
        return matched(" ".join(fifty[:shared] + others[: size - shared]), product).candidates != ()

    assert (close(37, 50), close(38, 50)) == (False, True)  # 74% and 76%
    assert (close(3, 4), close(2, 3)) == (True, False)  # 75% and 66%
    assert (close(2, 2), close(1, 1)) == (True, False)  # one shared word is never enough


def test_at_most_five_candidates_are_kept_the_most_similar_first_then_by_id() -> None:
    same = [a_product("WD SN770 2TB", number=number) for number in (7, 3, 5, 1, 6, 2)]
    best = a_product("WD SN770 1TB", number=9)

    match = matched("WD SN770 1TB", *same, best, policy=TextMatchPolicy(candidate_from=60))

    assert [product_id.value.int for product_id in candidates_of(match)] == [9, 1, 2, 3, 5]
    limited = matched("WD SN770 1TB", *same, best, policy=TextMatchPolicy(candidate_from=60, max_candidates=1))
    assert candidates_of(limited) == [best.product_id]


@pytest.mark.parametrize(
    ("title", "name", "links"),
    [
        ("Kit Corsair Vengeance 2x8GB", "Corsair Vengeance 2x8GB", None),
        ("Kit Corsair Vengeance 2x8GB", "Kit Corsair Vengeance 2x8GB", True),
        ("Combo Corsair Vengeance 2x8GB", "Kit Corsair Vengeance 2x8GB", None),
        ("Combo Corsair Vengeance 2x8GB", "Combo Corsair Vengeance 2x8GB", True),
        ("Corsair Vengeance 2x8GB", "Kit Corsair Vengeance 2x8GB", False),
    ],
)
def test_a_marked_listing_is_compared_only_with_products_with_its_mark(
    title: str, name: str, links: bool | None
) -> None:
    product = a_product(name, "Corsair", "Vengeance 2x8GB")

    match = matched(title, product)

    assert linked_to(match) == (product.product_id if links else None)
    assert bool(match.candidates) == (links is not None)


@pytest.mark.parametrize("limit", [5, 1])
def test_the_linked_product_is_always_among_the_candidates(limit: int) -> None:
    title = f"Galax RTX 4070 {LONG} {' '.join(LETTERS[:5])}"
    assert len(title.split()) == 22
    right = a_product(f"{title} Azul Fosco Slim", "Galax", "RTX 4070", number=9)
    closer = [a_product(f"{title} Pro", "Galax", "RTX 4070", number=number) for number in range(1, 7)]

    match = matched(title, *closer, right, policy=TextMatchPolicy(max_candidates=limit))

    assert match.linked == TextCandidate(right.product_id, 93)
    kept = [candidate.product_id.value.int for candidate in match.candidates]
    assert kept == [*range(1, limit), 9]  # it takes the last place, and the order stays


@pytest.mark.parametrize(
    ("title", "name", "links"),
    [
        ("AMD Ryzen 5 7600 Placa B650", "AMD Ryzen 5 7600 + Placa B650", False),
        ("AMD Ryzen 5 7600 + Placa B650", "AMD Ryzen 5 7600 + Placa B650", True),
        ("AMD Ryzen 5 7600 Placa B650", "AMD Ryzen 5 7600 Placa B650", True),
    ],
)
def test_the_marks_must_be_equal_for_text_to_link(title: str, name: str, links: bool) -> None:
    product = a_product(name, "AMD", "Ryzen 5 7600 Placa B650")

    match = matched(title, product)

    assert match.candidates == (TextCandidate(product.product_id, 100),)
    assert linked_to(match) == (product.product_id if links else None)


def test_no_product_gives_nothing() -> None:
    assert matched("WD SN770 1TB") == TextMatch()


def test_texts_without_words_have_no_similarity() -> None:
    empty = ProductText.of("")

    assert similarity_of(empty, empty) == 0
    assert matched("--", a_product("+ -", number=uuid.uuid4().int)) == TextMatch()


def test_the_default_limits_are_those_of_the_rules() -> None:
    policy = TextMatchPolicy()

    assert (policy.auto_confirm_above, policy.candidate_from, policy.max_candidates) == (90, 75, 5)


@pytest.mark.parametrize(
    "limits",
    [{"auto_confirm_above": -1}, {"auto_confirm_above": 101}, {"candidate_from": -1}, {"candidate_from": 101}],
)
def test_a_limit_outside_0_to_100_is_refused(limits: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="percentage"):
        TextMatchPolicy(**limits)


def test_keeping_no_candidate_is_refused() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        TextMatchPolicy(max_candidates=0)
