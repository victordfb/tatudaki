import pytest

from cava.core.identification.domain.match_decision import Conflict, Linked, MatchBasis, Unmatched
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.codes_product_matcher import CodesProductMatcher
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository
from cava.core.shared_kernel.result import Ok

EAN, WRONG_EAN, OTHER_EAN, UNKNOWN_EAN = "0730143314442", "0730143314443", "4006381333931", "5901234123457"
MPN = "100-100001015BOX"
codes = ProductIdentifiers.from_texts
P1 = Product(ProductId.new(), "Ryzen 5 7600", codes((EAN,), "AMD", "Ryzen 5 7600", "100100001015BOX"))
P2 = Product(ProductId.new(), "Core i5", codes((OTHER_EAN,), "Intel", "Core i5", "BX8071514400"))
BY_EAN, BY_MPN = Linked(P1.product_id, MatchBasis.EAN), Linked(P1.product_id, MatchBasis.MPN)


@pytest.fixture
def products() -> InMemoryProductRepository:
    products = InMemoryProductRepository()
    for product in (P1, P2):
        assert products.add(product) == Ok(None)
    return products


@pytest.fixture
def matcher(products: InMemoryProductRepository) -> CodesProductMatcher:
    return CodesProductMatcher(products)


def test_a_12_digit_code_finds_the_product_of_the_13_digit_one(matcher: CodesProductMatcher) -> None:
    assert matcher.match(codes(("730143314442",))) == BY_EAN


def test_an_invalid_ean_is_ignored_and_the_mpn_links(matcher: CodesProductMatcher) -> None:
    assert matcher.match(codes((WRONG_EAN,), "AMD", mpn=MPN)) == BY_MPN


def test_the_basis_is_ean_when_both_codes_agree(matcher: CodesProductMatcher) -> None:
    assert matcher.match(codes((EAN,), "AMD", mpn=MPN)) == BY_EAN


def test_codes_of_two_products_conflict(matcher: CodesProductMatcher) -> None:
    assert matcher.match(codes((EAN,), "Intel", mpn="BX8071514400")) == Conflict(P1.product_id, P2.product_id)
    assert matcher.match(codes((OTHER_EAN,), "AMD", mpn=MPN)) == Conflict(P2.product_id, P1.product_id)


def test_an_unknown_ean_does_not_block_the_mpn_and_is_not_learned(
    matcher: CodesProductMatcher, products: InMemoryProductRepository
) -> None:
    assert matcher.match(codes((UNKNOWN_EAN,), "AMD", mpn=MPN)) == BY_MPN

    assert products.get(P1.product_id) == P1
    assert matcher.match(codes((UNKNOWN_EAN,))) == Unmatched()


def test_an_unknown_mpn_does_not_block_the_ean(matcher: CodesProductMatcher) -> None:
    assert matcher.match(codes((EAN,), "AMD", mpn="N/A")) == BY_EAN


@pytest.mark.parametrize(
    "identifiers",
    [
        codes(),
        codes((WRONG_EAN,)),
        codes((UNKNOWN_EAN,), "AMD", mpn="unknown"),
        codes((), None, mpn=MPN),
        codes((), "Intel", mpn=MPN),
        codes((), "Advanced Micro Devices", mpn=MPN),
        codes((), "AMD", "Ryzen 5 7600"),
        codes((), "AMD", mpn="N/A"),
    ],
)
def test_nothing_usable_or_known_is_unmatched(matcher: CodesProductMatcher, identifiers: ProductIdentifiers) -> None:
    assert matcher.match(identifiers) == Unmatched()


def test_without_products_everything_is_unmatched() -> None:
    matcher = CodesProductMatcher(InMemoryProductRepository())

    assert matcher.match(codes((EAN,), "AMD", "Ryzen 5 7600", MPN)) == Unmatched()


def test_several_gtins_count_when_they_agree_and_are_refused_when_they_do_not(matcher: CodesProductMatcher) -> None:
    assert matcher.match(codes((EAN, UNKNOWN_EAN))) == BY_EAN
    with pytest.raises(ValueError, match="different products"):
        matcher.match(codes((EAN, OTHER_EAN)))
