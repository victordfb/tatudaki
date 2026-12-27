import json
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.pichau.pichau_product_page import parse_product_page
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import changed, pichau_page

LOADED_AT = datetime(2026, 12, 27, 11, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.pichau.com.br"
RYZEN_URL = f"{SITE}/processador-amd-ryzen-5-7600"
UNAVAILABLE_URL = f"{SITE}/memoria-exemplo-16gb-ddr5"
RYZEN = pichau_page("product_ryzen_5_7600")
UNAVAILABLE = pichau_page("product_unavailable")
NOT_FOUND = pichau_page("product_not_found")
TITLE = "Processador AMD Ryzen 5 7600, 6-Core, 12-Threads, 3.8GHz, AM5, 100-100001015BOX"
CARD, PIX = Money.of("1176.35"), Money.of("999.90")

SKU, URL_KEY = '"sku": "PCH-RYZEN-7600",', '"url_key": "processador-amd-ryzen-5-7600",'
NAME = f'"name": "{TITLE}",\n        "url_key"'
FINAL_PRICE, AVISTA, METHOD = '"final_price": 1176.35,', '"avista": 999.9,', '"avista_method": "PIX",'
IN_STOCK, OPEN_BOX = '"stock_status": "IN_STOCK",', '"openbox": false,'
AVAILABILITY = '"availability": "https://schema.org/InStock",'
DECLARED_CONDITION = '"itemCondition": "https://schema.org/NewCondition",'
DECLARED_SELLER = '"name": "Pichau"'
SOLD_BY = "Vendido e entregue por <strong>Pichau</strong>"
MODEL_LABEL = "<b>Modelo:</b> Ryzen 5 7600"
STRUCTURED = RYZEN[RYZEN.index('<script type="application/ld+json">') : RYZEN.index('<script id="__NEXT_DATA__"')]
HALF_EMOJI = "\ud83d"


def loaded(html: str, url: str = RYZEN_URL, *, final_url: str | None = None, status: int = 200) -> LoadedPage:
    return LoadedPage(url, final_url or url, status, html, LOADED_AT)


def seen(html: str, url: str = RYZEN_URL, *, final_url: str | None = None) -> ObservedListing:
    result = parse_product_page(loaded(html, url, final_url=final_url))
    assert isinstance(result, Ok), result
    assert isinstance(result.value, ObservedListing)
    return result.value


def problem(page: LoadedPage) -> str:
    """What the failure says after the page's address."""
    result = parse_product_page(page)
    assert isinstance(result, Err), result
    assert result.error.kind is FailureKind.UNREADABLE
    address, _, text = result.error.detail.partition(": ")
    assert address == page.requested_url
    return text


def showing(html: str, own_text: str) -> str:
    """The page with one more paragraph about the product itself."""
    return changed(html, "<button>", f"<p>{own_text}</p><button>")


def without_prices(html: str) -> str:
    return re.sub(r'"pichau_prices": \{.*?\}', '"pichau_prices": {}', html, flags=re.DOTALL)


def without_codes(own_text: str = "sem códigos") -> str:
    html = changed(changed(RYZEN, STRUCTURED, ""), MODEL_LABEL, "")
    return showing(changed(html, '"marcas_info"', '"unrelated"'), own_text)


# R1: product page


def test_the_saved_page_of_the_ryzen() -> None:
    # The page also has an old price, a 12x line, a club price and other products with prices, limits and "Esgotado".
    assert seen(RYZEN) == ObservedListing(
        source_id=SourceId("pichau"),
        external_id="PCH-RYZEN-7600",
        seller=Seller("pichau", "Pichau"),
        url=RYZEN_URL,
        title=TITLE,
        condition=Condition.NEW,
        card_price=CARD,
        pix_price=PIX,
        stock=None,
        seen_at=LOADED_AT,
        per_customer_limit=None,
        identifiers=ListingIdentifiers(gtin="0730143314442", brand="AMD", model="Ryzen 5 7600", mpn="100-100001015BOX"),
    )


def test_the_saved_page_has_the_misleading_values_it_must_have() -> None:
    for text in ("1.399,90", "12x de R$ 98,03", "clube paga 1x", "1x de R$ 759,90", "Esgotado", "limite de 1 por CPF"):
        assert text in re.sub("</?b>", "", RYZEN)


@pytest.mark.parametrize("line", ["1x de R$ 1.099,90", "ou <b>1x</b> de <b>R$&nbsp;1.099,90</b>", "1X DE R$ 1099,90"])
def test_the_1x_price_is_the_card_price(line: str) -> None:
    listing = seen(showing(RYZEN, line))

    assert (listing.card_price, listing.pix_price) == (Money.of("1099.90"), PIX)


@pytest.mark.parametrize(
    "line",
    [
        "Clube Pichau: 1x de R$ 1.050,00",
        "1x de R$ 1.050,00 para assinantes",
        "Assinante paga 1x de R$ 1.050,00",
        "MEMBROS: 1x de R$ 1.050,00",
        "1x de R$ 1.050,00 no VIP",
        "11x de R$ 1.050,00",
        "<s>1x de R$ 1.050,00</s>",
        '<a href="/outro-produto">1x de R$ 1.050,00</a>',
    ],
)
def test_other_payment_lines_are_not_the_1x_price(line: str) -> None:
    assert seen(showing(RYZEN, line)).card_price == CARD


@pytest.mark.parametrize("avista", ["", '"avista": null,', '"avista": 0,'])
@pytest.mark.parametrize("method", [METHOD, ""], ids=["with a method", "without a method"])
def test_without_an_avista_price_only_the_card_price_is_kept(avista: str, method: str) -> None:
    listing = seen(changed(changed(RYZEN, AVISTA, avista), METHOD, method))

    assert (listing.card_price, listing.pix_price) == (CARD, None)


@pytest.mark.parametrize("method", ["Boleto", "Transferência", "PIX ou boleto", "PIXEL"])
def test_an_avista_price_by_another_method_is_not_pix(method: str) -> None:
    listing = seen(changed(RYZEN, METHOD, f'"avista_method": "{method}",'))

    assert (listing.card_price, listing.pix_price) == (CARD, None)


@pytest.mark.parametrize("method", ["pix", "Pix", " PIX "])
def test_the_pix_method_may_be_written_in_any_case(method: str) -> None:
    assert seen(changed(RYZEN, METHOD, f'"avista_method": "{method}",')).pix_price == PIX


@pytest.mark.parametrize("method", ["", '"avista_method": null,', '"avista_method": " ",', '"avista_method": 1,'])
def test_an_avista_price_without_a_method_is_unreadable(method: str) -> None:
    assert "avista_method" in problem(loaded(changed(RYZEN, METHOD, method)))


@pytest.mark.parametrize(
    ("html", "named"),
    [
        (changed(RYZEN, AVISTA, '"avista": 1176.36,'), "avista"),
        (showing(RYZEN, "1x de R$ 1.176,36"), "1x"),
        (showing(RYZEN, "1x de R$ 999,89"), "1x"),
        (showing(RYZEN, "1x de R$ 1.099,90</p><p>1x de R$ 1.100,00"), "1x"),
        (showing(changed(RYZEN, FINAL_PRICE, ""), "1x de R$ 99,90"), "1x"),
    ],
    ids=["PIX above regular", "1x above regular", "1x below PIX", "two 1x prices", "1x below PIX, no regular"],
)
def test_contradictory_prices_are_unreadable(html: str, named: str) -> None:
    assert named in problem(loaded(html))


@pytest.mark.parametrize("amount", ["999,90", "1.176,35"])
def test_a_1x_price_may_equal_the_pix_or_the_regular_price(amount: str) -> None:
    expected = Money.of(amount.replace(".", "").replace(",", "."))

    assert seen(showing(RYZEN, f"1x de R$ {amount}")).card_price == expected


def test_a_pix_price_equal_to_the_regular_price_is_kept() -> None:
    assert seen(changed(RYZEN, AVISTA, '"avista": 1176.35,')).pix_price == CARD


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        ("1100", "1100.00"),
        ("1099.905", "1099.91"),
        ("1000.005", "1000.01"),  # a float would give 1000.00
        ("1099.90499999999999999999", "1099.90"),  # and this one 1099.91
    ],
)
def test_prices_are_exact_and_rounded_half_up(number: str, expected: str) -> None:
    listing = seen(changed(changed(RYZEN, FINAL_PRICE, f'"final_price": {number},'), AVISTA, f'"avista": {number},'))

    assert (listing.card_price, listing.pix_price) == (Money.of(expected), Money.of(expected))


def test_15_percent_off_is_rounded_half_up() -> None:
    assert seen(changed(RYZEN, AVISTA, '"avista": 999.8975,')).pix_price == PIX


@pytest.mark.parametrize("value", ["0", "-5", "null", "true", '"1176.35"', "[]", "NaN", "1e999", "0.004", "1000000000"])
def test_a_price_that_is_not_a_possible_price_is_absent(value: str) -> None:
    html = changed(RYZEN, FINAL_PRICE, f'"final_price": {value},')

    assert (seen(html).card_price, seen(html).pix_price) == (None, PIX)
    assert "final_price" in problem(loaded(changed(html, AVISTA, "")))


def test_old_and_instalment_prices_never_replace_a_missing_price() -> None:
    html = changed(changed(RYZEN, FINAL_PRICE, ""), AVISTA, "")

    assert "final_price" in problem(loaded(html))


def test_missing_codes_do_not_fail_the_read() -> None:
    listing = seen(without_codes())

    assert listing.identifiers == ListingIdentifiers()
    assert listing.card_price == CARD


def test_codes_fall_back_to_the_embedded_data() -> None:
    html = changed(changed(RYZEN, STRUCTURED, ""), SKU, SKU + '"codigo_barra": "0730143314442",')

    assert (seen(html).identifiers.gtin, seen(html).identifiers.brand) == ("0730143314442", "AMD")


def test_a_bar_code_given_as_a_number_is_stored_as_shown() -> None:
    html = changed(changed(RYZEN, STRUCTURED, ""), SKU, SKU + '"codigo_barra": 730143314442,')

    assert seen(html).identifiers.gtin == "730143314442"


def test_the_structured_codes_win_over_the_embedded_ones() -> None:
    html = changed(RYZEN, SKU, SKU + '"codigo_barra": "7890000000017",')

    assert seen(html).identifiers.gtin == "0730143314442"


def test_the_gtin_field_is_used_when_there_is_no_gtin13() -> None:
    assert seen(changed(RYZEN, '"gtin13"', '"gtin"')).identifiers.gtin == "0730143314442"


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("EAN: 0730143314442", ListingIdentifiers(gtin="0730143314442")),
        ("GTIN</p><p>0730143314442", ListingIdentifiers(gtin="0730143314442")),
        ("<b>Part Number:</b> 100-1", ListingIdentifiers(mpn="100-1")),
        ("MPN: 100-1", ListingIdentifiers(mpn="100-1")),
        ("Modelo: Ryzen 5", ListingIdentifiers(model="Ryzen 5")),
        ("SKU: PCH-RYZEN-7600", ListingIdentifiers()),
    ],
)
def test_codes_fall_back_to_their_labels(label: str, expected: ListingIdentifiers) -> None:
    assert seen(without_codes(label)).identifiers == expected


def test_the_sku_is_never_used_as_the_mpn() -> None:
    html = changed(RYZEN, '"mpn": "100-100001015BOX",', '"sku": "PCH-RYZEN-7600",')

    assert seen(html).identifiers.mpn is None


def test_the_address_loses_its_query_string_and_fragment() -> None:
    listing = seen(RYZEN, f"{RYZEN_URL}?origem=busca#avaliacoes")

    assert (listing.url, listing.seen_at) == (RYZEN_URL, LOADED_AT)


# R2: identity


def test_a_numeric_sku_is_an_id_too() -> None:
    assert seen(changed(RYZEN, SKU, '"sku": 7600,')).external_id == "7600"


def test_a_new_address_is_the_same_listing() -> None:
    renamed = changed(RYZEN, URL_KEY, '"url_key": "novo-nome",')

    assert seen(renamed, final_url=f"{SITE}/novo-nome") == replace(seen(RYZEN), url=f"{SITE}/novo-nome")


def test_a_url_key_that_differs_from_the_final_address_is_unreadable() -> None:
    assert "url_key" in problem(loaded(changed(RYZEN, URL_KEY, '"url_key": "outro-produto",')))
    assert "url_key" in problem(loaded(RYZEN, final_url=f"{SITE}/novo-nome"))


@pytest.mark.parametrize("url_key", ["", '"url_key": null,'])
def test_a_missing_url_key_is_accepted(url_key: str) -> None:
    assert seen(changed(RYZEN, URL_KEY, url_key)) == seen(RYZEN)


# R3: limit per customer


@pytest.mark.parametrize(
    ("text", "limit"),
    [
        ("limite de 2 por CPF", 2),
        ("Limite de <strong>2</strong>&nbsp;unidades por cliente", 2),
        ("limite de 5 por CPF</p><p>limite de 2 por cliente", 2),
        ("limite de 2 por CPF</p><p>limite de 5 por cliente", 2),
        ('<a href="/outro-produto">limite de 2 por CPF</a>', None),
        ("restam 2 unidades", None),
    ],
)
def test_the_limit_per_customer(text: str, limit: int | None) -> None:
    listing = seen(showing(RYZEN, text))

    assert (listing.per_customer_limit, listing.stock) == (limit, None)


# R4: out of stock


def test_the_saved_unavailable_page() -> None:
    listing = seen(UNAVAILABLE, UNAVAILABLE_URL)

    assert (listing.external_id, listing.stock) == ("PCH-MEM-16GB", 0)
    assert (listing.card_price, listing.pix_price) == (Money.of("470.47"), Money.of("399.90"))


OUT_OF_STOCK_SIGNS = {
    "data": changed(RYZEN, IN_STOCK, '"stock_status": "OUT_OF_STOCK",'),
    "structured data": changed(RYZEN, "https://schema.org/InStock", "https://schema.org/OutOfStock"),
    "esgotado": showing(RYZEN, "Esgotado"),
    "indisponível": showing(RYZEN, "INDISPONÍVEL"),
    "produto esgotado": showing(RYZEN, "Produto <b>esgotado</b>"),
    "produto indisponível": showing(RYZEN, "Produto indisponível"),
}


@pytest.mark.parametrize("html", OUT_OF_STOCK_SIGNS.values(), ids=OUT_OF_STOCK_SIGNS.keys())
def test_each_sign_of_being_out_of_stock_is_enough(html: str) -> None:
    assert (seen(html).stock, seen(html).card_price) == (0, CARD)

    priceless = seen(without_prices(html))
    assert (priceless.stock, priceless.card_price, priceless.pix_price) == (0, None, None)


@pytest.mark.parametrize(
    "text", ["Avise-me", "Restam 3 unidades", "O modelo anterior está esgotado", '<a href="/outro">Esgotado</a>']
)
def test_other_texts_are_not_a_sign_of_being_out_of_stock(text: str) -> None:
    assert seen(showing(RYZEN, text)).stock is None


STOCK_STATUSES = [
    "",
    '"stock_status": null,',
    '"stock_status": "MARKER",',
    '"stock_status": true,',
    '"stock_status": [],',
]


@pytest.mark.parametrize("status", STOCK_STATUSES)
def test_an_unknown_stock_status_needs_another_sign(status: str) -> None:
    html = changed(RYZEN, IN_STOCK, status)

    detail = problem(loaded(html))
    assert "stock_status" in detail
    assert "MARKER" not in detail
    assert seen(showing(html, "Esgotado")).stock == 0


# R5: condition and seller


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (changed(RYZEN, OPEN_BOX, '"openbox": true,'), Condition.USED),
        (changed(RYZEN, OPEN_BOX, '"openbox": 1,'), Condition.USED),
        (changed(RYZEN, OPEN_BOX, '"openbox": 0,'), Condition.NEW),
        (showing(RYZEN, "Open Box"), Condition.USED),
        (showing(RYZEN, "Produto usado"), Condition.USED),
        (showing(RYZEN, "Recondicionado"), Condition.REFURBISHED),
        (changed(RYZEN, NAME, '"name": "Ryzen 5 7600 (Recondicionado)", "url_key"'), Condition.REFURBISHED),
        (changed(RYZEN, NAME, '"name": "Ryzen 5 7600 Open Box", "url_key"'), Condition.USED),
        (changed(RYZEN, "NewCondition", "RefurbishedCondition"), Condition.REFURBISHED),
        (changed(RYZEN, "NewCondition", "UsedCondition"), Condition.USED),
        (changed(RYZEN, DECLARED_CONDITION, ""), Condition.NEW),
        (changed(RYZEN, STRUCTURED, ""), Condition.NEW),
        (changed(changed(RYZEN, DECLARED_CONDITION, ""), OPEN_BOX, '"openbox": true,'), Condition.USED),
    ],
)
def test_the_condition(html: str, expected: Condition) -> None:
    assert seen(html).condition is expected


@pytest.mark.parametrize(
    "flag", ["", *(f'"openbox": {value},' for value in ("null", '"false"', "2", "-1", "1.0", "[]"))]
)
def test_an_open_box_flag_that_cannot_be_read_is_unreadable(flag: str) -> None:
    assert "openbox" in problem(loaded(changed(RYZEN, OPEN_BOX, flag)))


@pytest.mark.parametrize(
    "text",
    [
        "Vendido por Outra Loja",
        "Vendido por: <b>Outra Loja</b>",
        "VENDIDO E ENTREGUE POR OUTRA LOJA",
        "Vendido por</p><p>Outra Loja",
        'Vendido por <a href="/outra-loja">Outra Loja</a>',
        "Vendido por Outra Loja e entregue por Pichau",
        "Entregue por Pichau e vendido por Outra Loja",
        "Este produto é vendido por Outra Loja",
        "Este produto é vendido por</p><p>Outra Loja",
        "Vendido por Pichau e vendido por Outra Loja",
        "Vendido por",
        "Vendido por unidade",  # not a seller, but a failed read is the safe side
        f"Vendido por Outra Loja {HALF_EMOJI}",
    ],
)
def test_a_text_that_names_another_seller_is_unreadable(text: str) -> None:
    assert "Outra" not in problem(loaded(changed(RYZEN, SOLD_BY, text)))
    problem(loaded(showing(RYZEN, text)))  # also beside the text that names Pichau


@pytest.mark.parametrize(
    "text",
    [
        "Vendido por Pichau",
        "Vendido por: <b>PICHAU</b>",
        "Vendido por</p><p>Pichau",
        "Este produto é vendido por</p><p>Pichau",
        "Entregue por Outra Loja e vendido por Pichau",
        "",
    ],
)
def test_pichau_or_no_seller_text_is_accepted(text: str) -> None:
    assert seen(changed(RYZEN, SOLD_BY, text)) == seen(RYZEN)


@pytest.mark.parametrize(
    "name", ['"name": "Outra Loja"', '"name": "Loja Pichau Parceira"', '"name": "Outra Loja \\ud83d"']
)
def test_structured_data_that_names_another_seller_is_unreadable(name: str) -> None:
    """The last name is cut inside a char, as JavaScript leaves it: it is damaged, but it still is not Pichau."""
    html = changed(changed(RYZEN, DECLARED_SELLER, name), SOLD_BY, "")

    assert "Outra" not in problem(loaded(html))


def with_declared_seller(seller: object) -> str:
    """The page without its "Vendido por" text, so that only the JSON-LD speaks of a seller."""
    data, put_back = embedded(changed(RYZEN, SOLD_BY, ""), SCRIPTS[1])
    data["offers"]["seller"] = seller
    return put_back(data)


def test_a_list_of_sellers_that_names_another_one_is_unreadable() -> None:
    html = with_declared_seller([{"@type": "Organization", "name": "Outra Loja"}])

    assert "Outra" not in problem(loaded(html))


@pytest.mark.parametrize(
    "seller",
    [
        {"name": 7},
        {"name": False},
        {"name": ""},
        {"name": " "},
        {"name": ["Outra Loja"]},
        {"name": {"@value": "Outra Loja"}},
        "Outra Loja",
        f"Outra Loja {HALF_EMOJI}",
        f"Pichau {HALF_EMOJI}",
        "",
        7,
        [],
        [{"name": "Pichau"}],  # a list is not read, not even when it names only Pichau
    ],
    ids=repr,
)
def test_a_declared_seller_that_cannot_be_read_as_pichau_is_unreadable(seller: object) -> None:
    detail = problem(loaded(with_declared_seller(seller)))

    assert "seller" in detail
    assert "Outra" not in detail


@pytest.mark.parametrize("seller", [None, {}, {"name": None}, {"name": "PICHAU"}, "Pichau"], ids=repr)
def test_pichau_or_no_declared_seller_is_accepted(seller: object) -> None:
    assert seen(with_declared_seller(seller)) == seen(RYZEN)


def test_structured_data_without_a_seller_is_accepted() -> None:
    assert seen(changed(RYZEN, DECLARED_SELLER, '"unrelated": 1')) == seen(RYZEN)


# R7: gone pages and redirects


@pytest.mark.parametrize("status", [404, 410])
def test_a_missing_page_is_gone(status: int) -> None:
    assert parse_product_page(loaded("<p>nada</p>", status=status)) == Ok(ListingGone())


def test_the_not_found_page_is_gone() -> None:
    assert parse_product_page(loaded(NOT_FOUND)) == Ok(ListingGone())


def test_a_general_not_found_page_is_unreadable() -> None:
    problem(loaded(changed(NOT_FOUND, "Produto não encontrado", "Página não encontrada")))


@pytest.mark.parametrize("path", ["/", "/hardware", "/hardware/processadores"])
def test_a_redirect_elsewhere_is_unreadable(path: str) -> None:
    for html in (RYZEN, NOT_FOUND):
        problem(loaded(html, final_url=SITE + path))


def test_a_redirect_to_another_site_is_unreadable() -> None:
    problem(loaded(RYZEN, final_url="https://www.example.com/processador-amd-ryzen-5-7600"))


# R8: damaged pages


@pytest.mark.parametrize("field", ["sku", "name"])
@pytest.mark.parametrize("value", [None, "null", '" "', "true", "1.5", '["MARKER"]', '{"a": "MARKER"}'])
def test_a_product_needs_its_sku_and_name(field: str, value: str | None) -> None:
    old = SKU if field == "sku" else NAME
    rest = "" if field == "sku" else ' "url_key"'
    new = rest if value is None else f'"{field}": {value},{rest}'

    assert problem(loaded(changed(RYZEN, old, new))) == f"product.{field} is missing"


@pytest.mark.parametrize(
    "html",
    [
        "",
        "MARKER",
        "<html><body><h1>Confirme que MARKER é humano</h1></body></html>",
        '<script id="__NEXT_DATA__">{"MARKER": </script>',
        '<script id="__NEXT_DATA__">["MARKER"]</script>',
        '<script id="__NEXT_DATA__">{"props": {"pageProps": {"product": ["MARKER"]}}}</script>',
        f'<script id="__NEXT_DATA__">{"[" * 100_000}</script>',
        RYZEN[: RYZEN.index('"stock_status"')],
    ],
)
def test_a_page_without_its_data_is_unreadable(html: str) -> None:
    detail = problem(loaded(html))

    assert "__NEXT_DATA__" in detail
    assert "MARKER" not in detail


@pytest.mark.parametrize(
    "structured",
    [
        "",
        '<script type="application/ld+json">{damaged</script>',
        '<script type="application/ld+json">[1, null, {"@type": 5}]</script>',
        '<script type="application/ld+json">{"@type": "Product", "gtin13": 7, "brand": 1, "offers": "x"}</script>',
    ],
)
def test_without_structured_data_the_other_fields_still_count(structured: str) -> None:
    listing = seen(showing(changed(RYZEN, STRUCTURED, structured), "EAN: 0730143314442"))

    assert (listing.card_price, listing.pix_price) == (CARD, PIX)
    assert (listing.identifiers.gtin, listing.identifiers.brand) == ("0730143314442", "AMD")


type Path = tuple[str, ...]


def embedded(html: str, start: str) -> tuple[dict[str, Any], Callable[[Any], str]]:
    """The JSON of the script that starts so, and a function that puts another JSON in its place."""
    begin = html.index(start) + len(start)
    end = html.index("</script>", begin)
    return json.loads(html[begin:end]), lambda data: html[:begin] + json.dumps(data) + html[end:]


def leaves(data: object, path: Path = ()) -> list[Path]:
    if not isinstance(data, dict):
        return [path]
    below = [leaf for key, value in data.items() for leaf in leaves(value, (*path, key))]
    return [*([path] if path else []), *below]


SCRIPTS = ['<script id="__NEXT_DATA__" type="application/json">', '<script type="application/ld+json">']
FIELDS = [(start, path) for start in SCRIPTS for path in leaves(embedded(RYZEN, start)[0])]
FIELD_IDS = [".".join(path) for _, path in FIELDS]
MISSING = object()


def with_field(start: str, path: Path, value: object) -> str:
    data, put_back = embedded(RYZEN, start)
    parent = data
    for key in path[:-1]:
        parent = parent[key]
    if value is MISSING:
        del parent[path[-1]]
    else:
        parent[path[-1]] = value
    return put_back(data)


@pytest.mark.parametrize(("start", "path"), FIELDS, ids=FIELD_IDS)
def test_no_damaged_field_raises_or_reaches_the_failure(start: str, path: Path) -> None:
    for value in (MISSING, None, True, 7, 1.5, -1, "", "MARKER", f"MARKER {HALF_EMOJI}", ["MARKER"], {"a": "MARKER"}):
        result = parse_product_page(loaded(with_field(start, path, value)))

        if isinstance(result, Err):
            assert result.error.kind is FailureKind.UNREADABLE
            assert result.error.detail.startswith(f"{RYZEN_URL}: ")
            assert "MARKER" not in result.error.detail
        else:
            assert isinstance(result.value, ObservedListing)
            assert_can_be_stored(result.value)


def assert_can_be_stored(listing: ObservedListing) -> None:
    codes = listing.identifiers
    texts = [listing.external_id, listing.url, listing.title, listing.seller.external_id, listing.seller.public_name]
    for text in [*texts, codes.gtin, codes.brand, codes.model, codes.mpn]:
        if text is not None:
            text.encode()  # raises on half of an emoji, as SQLite does


@pytest.mark.parametrize("field", ["sku", "name"])
def test_half_an_emoji_in_the_sku_or_name_is_a_failed_read(field: str) -> None:
    html = with_field(SCRIPTS[0], ("props", "pageProps", "product", field), f"MARKER {HALF_EMOJI}")

    assert problem(loaded(html)) == f"product.{field} is missing"


@pytest.mark.parametrize("label", ["EAN", "Part Number", "MPN", "Modelo"])
def test_half_an_emoji_in_a_label_is_a_missing_code(label: str) -> None:
    assert_can_be_stored(seen(without_codes(f"{label}: 12345678{HALF_EMOJI}")))


def test_a_damaged_address_is_unreadable() -> None:
    problem(loaded(RYZEN, final_url=RYZEN_URL + HALF_EMOJI))
    problem(loaded(RYZEN, final_url="https://[broken/processador"))
