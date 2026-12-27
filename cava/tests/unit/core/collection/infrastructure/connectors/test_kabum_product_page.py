import re
from dataclasses import replace
from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, ListingKey, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.kabum.kabum_product_page import parse_product_page
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import changed, kabum_page

LOADED_AT = datetime(2026, 12, 27, 11, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.kabum.com.br"
RYZEN_URL = f"{SITE}/produto/520369/processador-amd-ryzen-5-7600"
MARKETPLACE_URL = f"{SITE}/produto/200401/memoria-exemplo"
RYZEN = kabum_page("product_ryzen_5_7600")
MARKETPLACE = kabum_page("product_marketplace")
OUT_OF_STOCK = kabum_page("product_out_of_stock")
TITLE = "Processador AMD Ryzen 5 7600, 3.8GHz, AM5 - 100-100001015BOX"

PRICE, PIX = '"price": 1099.9,', '"priceWithDiscount": 989.91,'
CODE, NAME = '"code": 520369,', f'"code": 520369,\n        "name": "{TITLE}",'
AVAILABLE, OPEN_BOX, MARKETPLACE_FLAG = '"available": true,', '"isOpenbox": false', '"isMarketplace": false,'
DECLARED_NEW = ',\n    "itemCondition": "https://schema.org/NewCondition"'
STRUCTURED = RYZEN[RYZEN.index('<script type="application/ld+json">') : RYZEN.index('<script id="__NEXT_DATA__"')]


def loaded(html: str, url: str = RYZEN_URL, *, final_url: str | None = None, status: int = 200) -> LoadedPage:
    return LoadedPage(url, final_url or url, status, html, LOADED_AT)


def seen(html: str, url: str = RYZEN_URL) -> ObservedListing:
    result = parse_product_page(loaded(html, url))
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


def without_codes_in_the_data(own_text: str) -> str:
    return showing(changed(RYZEN, STRUCTURED, ""), own_text)


# R1: product page


def test_the_saved_page_of_the_ryzen() -> None:
    # The page also has an old price, a 10x line, a member price and other products with prices, limits and "Esgotado".
    assert seen(RYZEN) == ObservedListing(
        source_id=SourceId("kabum"),
        external_id="520369",
        seller=Seller("kabum", "KaBuM!"),
        url=RYZEN_URL,
        title=TITLE,
        condition=Condition.NEW,
        card_price=Money.of("1099.90"),
        pix_price=Money.of("989.91"),
        stock=None,
        seen_at=LOADED_AT,
        per_customer_limit=None,
        identifiers=ListingIdentifiers(gtin="0730143314442", brand="AMD", model="Ryzen 5 7600", mpn="100-100001015BOX"),
    )


@pytest.mark.parametrize(
    "line",
    [
        "1x de R$ 1.044,90",
        "ou <b>1x</b> de <b>R$&nbsp;1.044,90</b> no cartão",
        "1X DE R$ 1044,90 sem juros",
        "1x de R$ 1.044,90 ou 2x de R$ 549,95",
    ],
)
def test_the_1x_price_is_the_card_price(line: str) -> None:
    listing = seen(showing(RYZEN, line))

    assert (listing.card_price, listing.pix_price) == (Money.of("1044.90"), Money.of("989.91"))


@pytest.mark.parametrize(
    "line", ["11x de R$ 99,99", "21x de R$ 52,38", "Prime: 1x de R$ 900,00", "<s>1x de R$ 1,00</s>"]
)
def test_other_payment_lines_are_not_the_1x_price(line: str) -> None:
    assert seen(showing(RYZEN, line)).card_price == Money.of("1099.90")


def test_contradictory_1x_prices_are_unreadable() -> None:
    assert "1x" in problem(loaded(showing(RYZEN, "1x de R$ 1.044,90</p><p>1x de R$ 1.050,00")))
    assert "1x" in problem(loaded(showing(RYZEN, "1x de R$ 1.200,00")))


@pytest.mark.parametrize("line", ["Garantia estendida: 1x de R$ 99,90", "1x de R$ 989,90"])
@pytest.mark.parametrize("availability", [AVAILABLE, '"available": false,'], ids=["in stock", "out of stock"])
def test_a_1x_price_below_the_pix_price_is_unreadable(line: str, availability: str) -> None:
    html = changed(showing(RYZEN, line), AVAILABLE, availability)

    assert problem(loaded(html)) == "the 1x price is below product.priceWithDiscount"


def test_a_1x_price_below_the_pix_price_is_unreadable_without_a_regular_price() -> None:
    html = showing(changed(RYZEN, PRICE, ""), "1x de R$ 99,90")

    assert problem(loaded(html)) == "the 1x price is below product.priceWithDiscount"


@pytest.mark.parametrize(("line", "card"), [("1x de R$ 989,91", "989.91"), ("1x de R$ 1.099,90", "1099.90")])
def test_a_1x_price_may_equal_the_pix_or_the_regular_price(line: str, card: str) -> None:
    listing = seen(showing(RYZEN, line))

    assert (listing.card_price, listing.pix_price) == (Money.of(card), Money.of("989.91"))


def test_the_1x_price_of_a_warranty_beside_the_one_of_the_product_is_unreadable() -> None:
    html = showing(RYZEN, "1x de R$ 1.044,90</p><p>Garantia estendida: 1x de R$ 99,90")

    assert problem(loaded(html)) == "the page shows different 1x prices"


def test_without_a_pix_price_a_low_1x_price_cannot_be_noticed() -> None:
    html = showing(changed(RYZEN, PIX, ""), "Garantia estendida: 1x de R$ 99,90")

    assert seen(html).card_price == Money.of("99.90")  # a known limit of the rule, recorded in Q35


OVERSIZED = ["1.000.000.000,00", "1000000000", "9" * 30 + ",00", "999." * 9 + "999,00", "9" * 5000]
OVERSIZED_IDS = ["a billion", "a billion without dots", "30 digits", "30 digits with dots", "5000 digits"]


@pytest.mark.parametrize("amount", OVERSIZED, ids=OVERSIZED_IDS)
def test_an_oversized_1x_price_counts_as_missing(amount: str) -> None:
    html = showing(RYZEN, f"1x de R$ {amount}")

    assert seen(html) == seen(RYZEN)
    assert seen(changed(html, PRICE, "")).card_price is None
    assert "price" in problem(loaded(changed(changed(html, PRICE, ""), PIX, "")))


def test_an_oversized_1x_price_does_not_hide_a_good_one() -> None:
    html = showing(RYZEN, f"1x de R$ {'9' * 30}</p><p>1x de R$ 1.044,90")

    assert seen(html).card_price == Money.of("1044.90")


@pytest.mark.parametrize("amount", ["999.999.999,99", "999999999,99"])
def test_the_largest_1x_price_is_read(amount: str) -> None:
    html = showing(RYZEN, f"1x de R$ {amount}")

    assert problem(loaded(html)) == "the 1x price is above product.price"
    assert seen(changed(html, PRICE, "")).card_price == Money.of("999999999.99")


@pytest.mark.parametrize("pix", ["", '"priceWithDiscount": null,', '"priceWithDiscount": 0,'])
def test_without_a_pix_price_only_the_card_price_is_kept(pix: str) -> None:
    listing = seen(changed(RYZEN, PIX, pix))

    assert (listing.card_price, listing.pix_price) == (Money.of("1099.90"), None)


def test_a_pix_price_above_the_regular_price_is_unreadable() -> None:
    assert "priceWithDiscount" in problem(loaded(changed(RYZEN, PIX, '"priceWithDiscount": 1099.91,')))


def test_a_pix_price_equal_to_the_regular_price_is_kept() -> None:
    assert seen(changed(RYZEN, PIX, '"priceWithDiscount": 1099.90,')).pix_price == Money.of("1099.90")


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        ("1100", "1100.00"),
        ("1099.905", "1099.91"),
        ("1099.904", "1099.90"),
        ("1000.005", "1000.01"),  # a float would give 1000.00
        ("1099.90499999999999999999", "1099.90"),  # and this one 1099.91
    ],
)
def test_prices_are_exact_and_rounded_half_up(number: str, expected: str) -> None:
    assert seen(changed(RYZEN, PRICE, f'"price": {number},')).card_price == Money.of(expected)


def test_missing_codes_do_not_fail_the_read() -> None:
    listing = seen(changed(without_codes_in_the_data("sem códigos"), "<b>Modelo:</b> Ryzen 5 7600", ""))

    assert listing.identifiers == ListingIdentifiers()
    assert listing.card_price == Money.of("1099.90")


@pytest.mark.parametrize("label", ["EAN: 0730143314442", "<b>GTIN</b>: 0730143314442", "EAN</p><p>0730143314442"])
def test_the_gtin_falls_back_to_its_label_and_keeps_its_zeros(label: str) -> None:
    assert seen(without_codes_in_the_data(label)).identifiers.gtin == "0730143314442"


@pytest.mark.parametrize("label", ["Part Number: 100-100001015BOX", "MPN: 100-100001015BOX"])
def test_the_mpn_falls_back_to_its_label(label: str) -> None:
    assert seen(without_codes_in_the_data(label)).identifiers.mpn == "100-100001015BOX"


def test_the_gtin_field_is_used_when_there_is_no_gtin13() -> None:
    assert seen(changed(RYZEN, '"gtin13"', '"gtin"')).identifiers.gtin == "0730143314442"


def test_the_address_loses_its_query_string_and_fragment() -> None:
    page = loaded(RYZEN, f"{RYZEN_URL}?origem=busca#avaliacoes")

    result = parse_product_page(page)

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert (result.value.url, result.value.seen_at) == (RYZEN_URL, LOADED_AT)


# R2: limit per customer


def test_the_saved_page_with_a_limit() -> None:
    listing = seen(kabum_page("product_limit_per_cpf"), f"{SITE}/produto/200201/ssd-exemplo")

    assert (listing.per_customer_limit, listing.stock) == (2, None)  # "restam 7 unidades" is not a stock


@pytest.mark.parametrize(
    "text",
    [
        "limite de 3 por CPF",
        "Limite de <strong>3</strong> por CPF",
        "limite&nbsp;de&nbsp;3&nbsp;por&nbsp;CPF",
        "LIMITE DE 3 UNIDADES POR CPF",
        "limite de 3 unidade(s) por cliente",
        "Oferta com limite de 3 por cliente.",
        "limite de 5 por CPF</p><p>limite de 3 por cliente",
        "limite de 3 por CPF</p><p>limite de 5 por cliente",
    ],
)
def test_the_limit_per_customer(text: str) -> None:
    assert seen(showing(RYZEN, text)).per_customer_limit == 3


# R3: out of stock


def test_the_saved_out_of_stock_page() -> None:
    listing = seen(OUT_OF_STOCK, f"{SITE}/produto/200301/placa-exemplo")

    assert (listing.stock, listing.card_price) == (0, Money.of("2199.90"))


def test_an_out_of_stock_page_needs_no_price() -> None:
    html = changed(changed(OUT_OF_STOCK, '"price": 2199.9,', ""), '"priceWithDiscount": 1979.91,', "")
    listing = seen(html, f"{SITE}/produto/200301/placa-exemplo")

    assert (listing.stock, listing.card_price, listing.pix_price) == (0, None, None)


@pytest.mark.parametrize(
    "html",
    [
        changed(RYZEN, AVAILABLE, '"available": false,'),
        changed(RYZEN, "https://schema.org/InStock", "https://schema.org/OutOfStock"),
        showing(RYZEN, "Esgotado"),
        showing(RYZEN, "<b>PRODUTO</b> ESGOTADO"),
    ],
    ids=["data", "structured data", "text", "longer text"],
)
def test_any_sign_of_being_out_of_stock_wins(html: str) -> None:
    assert seen(html).stock == 0


def test_esgotado_inside_a_sentence_is_not_a_sign() -> None:
    assert seen(showing(RYZEN, "O modelo anterior foi esgotado em 2024")).stock is None


# R4: marketplace


def test_a_marketplace_page_belongs_to_its_seller() -> None:
    listing = seen(MARKETPLACE, MARKETPLACE_URL)

    assert listing.key == ListingKey(SourceId("kabum"), "98765", "200401")
    assert listing.seller == Seller("98765", "Loja Exemplo", reputation=None)


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ('"sellerId": 98765,', "", "sellerId"),
        ('"sellerId": 98765,', '"sellerId": " ",', "sellerId"),
        ('"sellerId": 98765,', '"sellerId": true,', "sellerId"),
        ('"sellerName": "Loja Exemplo",', "", "sellerName"),
        ('"sellerName": "Loja Exemplo",', '"sellerName": 7,', "sellerName"),
        ('"isMarketplace": true,', "", "isMarketplace"),
        ('"isMarketplace": true,', '"isMarketplace": false,', "sellerName"),  # a partner's name on Kabum's own page
    ],
)
def test_an_uncertain_seller_is_unreadable(old: str, new: str, field: str) -> None:
    assert field in problem(loaded(changed(MARKETPLACE, old, new), MARKETPLACE_URL))


# R5: condition


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (changed(RYZEN, OPEN_BOX, '"isOpenbox": true'), Condition.USED),
        (showing(RYZEN, "Open Box"), Condition.USED),
        (showing(RYZEN, "Produto usado"), Condition.USED),
        (showing(RYZEN, "Recondicionado"), Condition.REFURBISHED),
        (showing(RYZEN, "Condição: recondicionado"), Condition.REFURBISHED),
        (changed(RYZEN, NAME, f'{CODE} "name": "Ryzen 5 7600 (Recondicionado)",'), Condition.REFURBISHED),
        (changed(RYZEN, NAME, f'{CODE} "name": "Ryzen 5 7600 - Open Box",'), Condition.USED),
        (changed(RYZEN, "NewCondition", "RefurbishedCondition"), Condition.REFURBISHED),
        (changed(RYZEN, "NewCondition", "UsedCondition"), Condition.USED),
        (changed(RYZEN, "NewCondition", "SomethingElse"), Condition.UNKNOWN),
    ],
)
def test_the_condition(html: str, expected: Condition) -> None:
    assert seen(html).condition is expected


def test_the_default_condition_depends_on_the_seller() -> None:
    assert seen(changed(RYZEN, DECLARED_NEW, "")).condition is Condition.NEW
    assert seen(changed(MARKETPLACE, DECLARED_NEW, ""), MARKETPLACE_URL).condition is Condition.UNKNOWN


def test_a_declared_condition_counts_for_a_marketplace_page() -> None:
    assert seen(MARKETPLACE, MARKETPLACE_URL).condition is Condition.NEW


# D8: which texts of the page are a mark, and which only describe something


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Item: seminovo", Condition.USED),
        ("Recondicionado " + "x" * 45, Condition.REFURBISHED),  # 60 characters
        ("Recondicionado " + "x" * 46, Condition.NEW),
        ("Compatível com placas usadas", Condition.NEW),
        ("Este produto é recondicionado", Condition.NEW),  # a known limit of the rule, recorded in Q35
    ],
    ids=["after a prefix", "60 characters", "61 characters", "a description", "not at the start"],
)
def test_a_condition_mark_starts_a_short_block(text: str, expected: Condition) -> None:
    assert seen(showing(RYZEN, text)).condition is expected


def test_a_condition_mark_counts_anywhere_in_the_title() -> None:
    html = changed(RYZEN, NAME, f'{CODE} "name": "{"x" * 80} este produto é recondicionado",')

    assert seen(html).condition is Condition.REFURBISHED


# R7: gone pages and redirects


@pytest.mark.parametrize("status", [404, 410])
def test_a_missing_page_is_gone(status: int) -> None:
    assert parse_product_page(loaded("<p>nada</p>", status=status)) == Ok(ListingGone())


def test_the_not_found_page_is_gone() -> None:
    assert parse_product_page(loaded(kabum_page("product_not_found"))) == Ok(ListingGone())


@pytest.mark.parametrize("path", ["/", "/hardware/processadores", "/produto/100102/processador-exemplo-b"])
def test_a_redirect_elsewhere_is_unreadable(path: str) -> None:
    for html in (RYZEN, kabum_page("product_not_found")):
        problem(loaded(html, final_url=SITE + path))


def test_a_new_slug_is_the_same_listing_with_a_new_address() -> None:
    result = parse_product_page(loaded(RYZEN, final_url=f"{SITE}/produto/520369/novo-nome"))

    assert result == Ok(replace(seen(RYZEN), url=f"{SITE}/produto/520369/novo-nome"))


# R8 and the edge case table: damaged pages


@pytest.mark.parametrize(
    ("old", "field"),
    [(CODE, "code"), (AVAILABLE, "available"), (MARKETPLACE_FLAG, "isMarketplace"), (OPEN_BOX, "isOpenbox")],
)
@pytest.mark.parametrize("value", [None, "null", '"MARKER"', "[1]", '{"a": 1}', "1.5"])
def test_a_missing_field_or_one_of_another_type_is_unreadable(old: str, field: str, value: str | None) -> None:
    ending = "," if old.endswith(",") else ""
    new = f'"unrelated": 1{ending}' if value is None else f'"{field}": {value}{ending}'

    detail = problem(loaded(changed(RYZEN, old, new)))

    assert field in detail
    assert "MARKER" not in detail


@pytest.mark.parametrize("name", ["", '"name": null,', '"name": "  ",', '"name": 5,', '"name": ["MARKER"],'])
def test_a_product_without_a_title_is_unreadable(name: str) -> None:
    assert problem(loaded(changed(RYZEN, NAME, CODE + name))) == "product.name is missing"


@pytest.mark.parametrize("value", ["0", "-5", "null", "true", '"1099.90"', "[]", "NaN", "Infinity", "1e999", "0.004"])
def test_a_price_that_is_not_a_positive_number_is_absent(value: str) -> None:
    html = changed(RYZEN, PRICE, f'"price": {value},')

    assert (seen(html).card_price, seen(html).pix_price) == (None, Money.of("989.91"))
    assert "price" in problem(loaded(changed(html, PIX, "")))


def test_a_page_of_another_product_is_unreadable() -> None:
    assert "code" in problem(loaded(changed(RYZEN, CODE, '"code": 520370,')))


@pytest.mark.parametrize(
    "html",
    [
        "",
        "MARKER",
        "<html><body><h1>Confirme que MARKER é humano</h1></body></html>",
        '<script id="__NEXT_DATA__">{"MARKER": </script>',
        '<script id="__NEXT_DATA__">["MARKER"]</script>',
        '<script id="__NEXT_DATA__">{"props": "MARKER"}</script>',
        '<script id="__NEXT_DATA__">{"props": {"pageProps": {"product": ["MARKER"]}}}</script>',
        f'<script id="__NEXT_DATA__">{"[" * 100_000}</script>',
        RYZEN[: RYZEN.index('"available"')],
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

    assert (listing.card_price, listing.pix_price) == (Money.of("1099.90"), Money.of("989.91"))
    assert listing.identifiers.gtin == "0730143314442"


@pytest.mark.parametrize(
    "structured",
    [
        '<script type="application/ld+json">{damaged</script>'
        '<script type="application/ld+json">{"@type": "Product", "gtin13": "1"}</script>'
        '<script type="application/ld+json">{"@type": "Product", "gtin13": "2"}</script>',
        '<script type="application/ld+json">[{"@type": "WebPage"}, {"@type": "Product", "gtin13": "1"}]</script>',
        '<script type="application/ld+json">{"@graph": [{"@type": ["Product"], "gtin13": "1"}]}</script>',
    ],
    ids=["several blocks", "a list", "a graph"],
)
def test_the_first_structured_product_is_used(structured: str) -> None:
    assert seen(changed(RYZEN, STRUCTURED, structured)).identifiers.gtin == "1"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('"code": 200401,\n        "name": "', '"code": 200401,\n        "name": "\\ud83d'),
        ('"sellerName": "', '"sellerName": "\\ud83d'),
        ('"@type": "Brand",\n    "name": "', '"@type": "Brand",\n    "name": "\\ud83d'),
        ('"gtin13": "', '"gtin13": "\\ud83d'),
        ('"mpn": "', '"mpn": "\\ud83d'),
    ],
    ids=["title", "seller", "brand", "gtin", "mpn"],
)
def test_text_that_cannot_be_stored_never_leaves_the_parser(old: str, new: str) -> None:
    """Half of an emoji, as a title cut in JavaScript leaves it: SQLite refuses it, and that ends the whole command."""
    result = parse_product_page(loaded(changed(MARKETPLACE, old, new), MARKETPLACE_URL))

    if isinstance(result, Ok):
        assert isinstance(result.value, ObservedListing)
        codes = result.value.identifiers
        texts = (result.value.title, result.value.seller.public_name, codes.gtin, codes.brand, codes.model, codes.mpn)
        assert not [text for text in texts if text and re.search("[\ud800-\udfff]", text)]


HALF_EMOJI = "\ud83d"


@pytest.mark.parametrize(
    ("old", "field"),
    [
        ('"code": 200401,\n        "name": "', "product.name"),
        ('"sellerName": "', "product.sellerName"),
        ('"sellerId": 98765', "product.sellerId"),
    ],
)
def test_a_damaged_title_or_partner_is_a_failed_read(old: str, field: str) -> None:
    new = '"sellerId": "98765\\ud83d"' if field == "product.sellerId" else old + "\\ud83d"

    detail = problem(loaded(changed(MARKETPLACE, old, new), MARKETPLACE_URL))

    assert detail.startswith(f"{field} is missing")


def test_a_damaged_seller_name_does_not_matter_on_a_page_of_kabum_itself() -> None:
    html = changed(RYZEN, '"sellerName": "KaBuM!"', '"sellerName": "KaBuM!\\ud83d"')

    assert seen(html) == seen(RYZEN)


@pytest.mark.parametrize(
    ("label", "code"),
    [("Part Number", "mpn"), ("MPN", "mpn"), ("Modelo", "model")],
)
@pytest.mark.parametrize("separator", [": ", "</p><p>"], ids=["same block", "next block"])
def test_a_damaged_label_is_a_missing_code(label: str, code: str, separator: str) -> None:
    html = changed(without_codes_in_the_data("MARKER"), "<b>Modelo:</b> Ryzen 5 7600", "")
    listing = seen(changed(html, "MARKER", f"{label}{separator}ABC-1{HALF_EMOJI}"))

    assert getattr(listing.identifiers, code) is None
    assert listing.card_price == Money.of("1099.90")


def test_a_damaged_code_in_the_data_falls_back_to_its_label() -> None:
    html = changed(changed(RYZEN, '"gtin13": "', '"gtin13": "\\ud83d'), '"mpn": "', '"mpn": "\\ud83d')
    listing = seen(showing(html, "EAN: 0730143314442</p><p>MPN: 100-100001015BOX"))

    assert (listing.identifiers.gtin, listing.identifiers.mpn) == ("0730143314442", "100-100001015BOX")


def test_a_half_emoji_written_as_a_reference_can_be_stored() -> None:
    model = seen(changed(RYZEN, "</b> Ryzen 5 7600", "</b> Ryzen 5 7600 &#xD83D;")).identifiers.model

    assert model is not None
    assert model.encode().startswith(b"Ryzen 5 7600")


def test_a_whole_emoji_is_kept() -> None:
    listing = seen(changed(RYZEN, NAME, f'{CODE} "name": "\\ud83d\\udd25 Ryzen 5 7600",'))

    assert listing.title == "\N{FIRE} Ryzen 5 7600"


def test_a_damaged_address_is_unreadable() -> None:
    problem(loaded(RYZEN, final_url=RYZEN_URL + HALF_EMOJI))
