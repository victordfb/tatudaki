import pytest

from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_addresses import (
    ItemId,
    catalog_address_of,
    host_of,
    item_address_of,
    sellers_address_of,
)

SITE = "https://www.mercadolivre.com.br"
ITEMS = "https://produto.mercadolivre.com.br"


@pytest.mark.parametrize(
    ("url", "clean_url"),
    [
        (f"{SITE}/p/MLB21621", f"{SITE}/p/MLB21621"),
        (f"{SITE}/ryzen-5-7600/p/MLB21621/", f"{SITE}/ryzen-5-7600/p/MLB21621/"),
        (f"{SITE}/ryzen-5-7600/p/MLB21621?x=1#y", f"{SITE}/ryzen-5-7600/p/MLB21621"),
        (f"{SITE}/p/MLB21621?pdp_filters=item_id:MLB7", f"{SITE}/p/MLB21621"),
        ("/p/MLB21621", f"{SITE}/p/MLB21621"),
        ("https://WWW.mercadolivre.com.br/p/MLB21621", f"{SITE}/p/MLB21621"),
    ],
)
def test_a_catalog_address(url: str, clean_url: str) -> None:
    address = catalog_address_of(url, SITE)

    assert address is not None
    assert (address.origin, address.catalog_id, address.url) == (SITE, "MLB21621", clean_url)


def test_the_addresses_built_from_a_catalog_product() -> None:
    address = catalog_address_of(f"{SITE}/ryzen-5-7600/p/MLB21621?x=1")

    assert address is not None
    assert address.sellers_url() == f"{SITE}/p/MLB21621/s"
    assert address.sellers_url(2) == f"{SITE}/p/MLB21621/s?page=2"
    offer_url = address.offer_url(ItemId("MLB7"))
    assert offer_url == f"{SITE}/p/MLB21621?pdp_filters=item_id:MLB7"
    stored = catalog_address_of(offer_url)
    assert stored is not None
    assert stored.sellers_url() == address.sellers_url()


@pytest.mark.parametrize("url", [f"{SITE}/p/MLB21621/s", f"{SITE}/ryzen/p/MLB21621/s?page=2"])
def test_a_sellers_address_is_not_a_catalog_address(url: str) -> None:
    address = sellers_address_of(url)

    assert address is not None
    assert address.catalog_id == "MLB21621"
    assert catalog_address_of(url) is None
    assert sellers_address_of(f"{SITE}/p/MLB21621") is None


@pytest.mark.parametrize("path", ["/MLB-43-ryzen-5-5600-_JM", "/MLB-43-_JM", "/MLB-43-ryzen-_JM?x=1#y"])
def test_an_item_address(path: str) -> None:
    address = item_address_of(ITEMS + path)

    assert address is not None
    assert (address.origin, address.item_id, address.url) == (ITEMS, "MLB43", ITEMS + path.partition("?")[0])
    assert catalog_address_of(ITEMS + path) is None


@pytest.mark.parametrize(
    "url",
    [
        "",
        SITE,
        f"{SITE}/p/MLA21621",
        f"{SITE}/p/MLB",
        f"{SITE}/p/MLB21621x",
        f"{SITE}/a/b/p/MLB21621",
        f"{SITE}/ryzen/up/MLBU900005",
        f"{SITE}/p/MLB21621/reviews",
        f"{SITE}/p/MLB{'1' * 21}",
        f"{SITE}/ryzen\ud83d/p/MLB21621",
        f"{ITEMS}/MLB-43-ryzen",
        f"{ITEMS}/MLB-x-ryzen-_JM",
        f"{ITEMS}/MLB-43-ryzen\ud83d-_JM",
        "https://[broken/p/MLB21621",
        "javascript:void(0)",
        "ftp://www.mercadolivre.com.br/p/MLB21621",
    ],
)
def test_other_addresses_are_not_recognized(url: str) -> None:
    assert (catalog_address_of(url), sellers_address_of(url), item_address_of(url)) == (None, None, None)


def test_the_host() -> None:
    assert host_of("https://Lista.mercadolivre.com.br/x") == "lista.mercadolivre.com.br"
    assert host_of("https://[broken") is None
