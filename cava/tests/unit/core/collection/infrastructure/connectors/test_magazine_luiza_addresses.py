import pytest

from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_addresses import (
    ProductAddress,
    is_another_product,
    product_address_of,
)

SITE = "https://www.magazineluiza.com.br"
CODE = "ghe0ba2bj1"
CLEAN = ProductAddress(CODE, f"{SITE}/p/{CODE}/")


@pytest.mark.parametrize(
    "url",
    [
        f"{SITE}/p/{CODE}",
        f"{SITE}/p/{CODE}/",
        f"{SITE}/processador-amd-ryzen-5-7600/p/{CODE}/",
        f"{SITE}/processador-amd-ryzen-5-7600/p/{CODE}/in/proc/",
        f"https://magazineluiza.com.br/p/{CODE}/",
        f"http://www.magazineluiza.com.br/p/{CODE}/",
        f"https://WWW.MagazineLuiza.com.br/p/{CODE}/?seller_id=x#avaliacoes",
        f"{SITE}/p/{CODE.upper()}/",
        f"  {SITE}/p/{CODE}/  ",
    ],
)
def test_a_product_address_is_normalized_to_the_code_address(url: str) -> None:
    assert product_address_of(url) == CLEAN


def test_a_relative_address_is_read_against_the_base() -> None:
    assert product_address_of(f"/p/{CODE}/", SITE) == CLEAN
    assert product_address_of(f"/slug/p/{CODE}/in/proc/", SITE) == CLEAN
    assert product_address_of(f"/p/{CODE}/") is None


@pytest.mark.parametrize(
    "code", ["ghe0ba2bj1", "kc5de7e3gb", "238980500", "0217201", "hb6jkc4ef2", "ab12cd34ef"], ids=str
)
def test_real_shaped_codes_are_accepted(code: str) -> None:
    assert product_address_of(f"{SITE}/p/{code}/") == ProductAddress(code, f"{SITE}/p/{code}/")


@pytest.mark.parametrize(
    "url",
    [
        f"{SITE}/p/abcde/",
        f"{SITE}/p/{'a' * 15}/",
        f"{SITE}/p/",
        f"{SITE}/p//",
        f"{SITE}/lojista/loja-exemplo/",
        f"{SITE}/busca/ryzen/",
        f"{SITE}/",
        f"{SITE}/a/b/p/{CODE}/",
        f"{SITE}/p/{CODE}-x/",
        f"https://www.example.com/p/{CODE}/",
        f"https://www.magazineluiza.com.br.example.com/p/{CODE}/",
        f"https://www.magazineluiza.com.br@example.com/p/{CODE}/",
        f"https://www.magazinevoce.com.br/p/{CODE}/",
        f"https://www.magalu.com/p/{CODE}/",
        f"ftp://www.magazineluiza.com.br/p/{CODE}/",
        f"javascript:void('/p/{CODE}/')",
        f"https://[broken/p/{CODE}/",
        f"{SITE}/x\ud83d/p/{CODE}/",
        f"{SITE}/p/{CODE}/x\ud83d",
        "",
    ],
)
def test_anything_else_is_no_product_address(url: str) -> None:
    assert product_address_of(url) is None


def test_the_boundaries_of_the_code_length() -> None:
    assert product_address_of(f"{SITE}/p/{'a' * 6}/") is not None
    assert product_address_of(f"{SITE}/p/{'a' * 14}/") is not None
    assert product_address_of(f"{SITE}/p/{'a' * 5}/") is None
    assert product_address_of(f"{SITE}/p/{'a' * 15}/") is None


def test_another_product_is_a_product_link_with_another_code() -> None:
    assert is_another_product("/p/kc5de7e3gb/", CLEAN)
    assert is_another_product(f"{SITE}/slug/p/238980500/in/proc/", CLEAN)


@pytest.mark.parametrize(
    "href",
    [
        f"/p/{CODE}/",
        f"/slug/p/{CODE}/in/proc/?x=1",
        f"{SITE}/p/{CODE.upper()}",
        "/busca/ryzen/",
        "/lojista/loja-exemplo/",
        "https://www.example.com/p/kc5de7e3gb/",
        "",
    ],
)
def test_the_same_product_or_a_non_product_link_is_not_another_product(href: str) -> None:
    assert not is_another_product(href, CLEAN)
