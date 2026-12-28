import pytest

from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_addresses import (
    ProductAddress,
    is_another_product,
    product_address_of,
)

SITE = "https://www.amazon.com.br"
ASIN = "B0CXAMD760"
CLEAN = ProductAddress(ASIN, f"{SITE}/dp/{ASIN}")


@pytest.mark.parametrize(
    "url",
    [
        f"{SITE}/dp/{ASIN}",
        f"{SITE}/dp/{ASIN}/",
        f"{SITE}/Processador-AMD-Ryzen/dp/{ASIN}",
        f"{SITE}/Processador-AMD-Ryzen/dp/{ASIN}/ref=sr_1_1?keywords=ryzen&sr=8-1",
        f"{SITE}/gp/product/{ASIN}",
        f"{SITE}/gp/product/{ASIN}/ref=x",
        f"https://amazon.com.br/dp/{ASIN}",
        f"http://www.amazon.com.br/dp/{ASIN}",
        f"https://WWW.Amazon.com.br/dp/{ASIN}?th=1&psc=1#avaliacoes",
        f"  {SITE}/dp/{ASIN}  ",
    ],
)
def test_a_product_address_is_normalized_to_the_asin_address(url: str) -> None:
    assert product_address_of(url) == CLEAN


def test_a_relative_address_is_read_against_the_base() -> None:
    assert product_address_of(f"/dp/{ASIN}", SITE) == CLEAN
    assert product_address_of(f"/dp/{ASIN}") is None


@pytest.mark.parametrize(
    "url",
    [
        f"{SITE}/s?k=ryzen",
        f"{SITE}/b/?node=1",
        f"{SITE}/",
        f"{SITE}/dp/",
        f"{SITE}/dp/B0CXAMD76",
        f"{SITE}/dp/B0CXAMD7601",
        f"{SITE}/dp/b0cxamd760",
        f"{SITE}/dp/B0CXAMD76-",
        f"{SITE}/gp/product/B0CXAMD76",
        f"{SITE}/a/b/dp/{ASIN}",
        f"https://www.example.com/dp/{ASIN}",
        f"https://www.amazon.com/dp/{ASIN}",
        f"https://www.amazon.com.br.example.com/dp/{ASIN}",
        f"https://www.amazon.com.br@example.com/dp/{ASIN}",
        f"https://smile.amazon.com.br/dp/{ASIN}",
        f"ftp://www.amazon.com.br/dp/{ASIN}",
        f"javascript:void('/dp/{ASIN}')",
        "https://[broken/dp/B0CXAMD760",
        f"{SITE}/x\ud83d/dp/{ASIN}",
        f"{SITE}/dp/{ASIN}/x\ud83d",
        "",
    ],
)
def test_anything_else_is_no_product_address(url: str) -> None:
    assert product_address_of(url) is None


def test_another_product_is_another_asin() -> None:
    assert is_another_product("/dp/B0CEXAMPL2/ref=sims", CLEAN)
    assert is_another_product("https://www.amazon.com.br/Slug/dp/B0CEXAMPL3", CLEAN)


@pytest.mark.parametrize(
    "href",
    [
        f"/dp/{ASIN}",
        f"/slug/dp/{ASIN}/ref=x",
        f"{SITE}/gp/product/{ASIN}?th=1",
        "/b/?node=1",
        "https://www.example.com/dp/B0CEXAMPL2",
        "",
    ],
)
def test_the_same_product_or_a_non_product_link_is_not_another_product(href: str) -> None:
    assert not is_another_product(href, CLEAN)
