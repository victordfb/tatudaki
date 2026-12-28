from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_product_page import parse_product_page
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import amazon_br_page, changed

LOADED_AT = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.amazon.com.br"
ASIN = "B0CXAMD760"
URL = f"{SITE}/dp/{ASIN}"
RYZEN = amazon_br_page("product_ryzen_5_7600")
AMAZON = Seller("amazon-br", "Amazon")
LOJA = Seller("A2EXAMPLE0001", "Loja Exemplo")
AVAILABILITY = '<div id="availability"><span>Em estoque</span></div>'
CORE_PRICE_START = '<div id="corePrice_feature_div">'


def loaded(html: str, url: str = URL, final_url: str | None = None, status: int = 200) -> LoadedPage:
    return LoadedPage(url, final_url or url, status, html, LOADED_AT)


def listing_of(html: str, known_seller: Seller | None = None) -> ObservedListing:
    result = parse_product_page(loaded(html), known_seller)
    assert isinstance(result, Ok), result
    assert isinstance(result.value, ObservedListing)
    return result.value


def assert_unreadable[T](result: Result[T, ConnectorFailure], about: str = "", url: str = URL) -> None:
    assert isinstance(result, Err), result
    assert result.error.kind is FailureKind.UNREADABLE
    assert result.error.detail.startswith(f"{url}: ")
    assert about in result.error.detail
    assert "MARKER" not in result.error.detail


def unreadable(html: str, about: str = "") -> None:
    assert_unreadable(parse_product_page(loaded(html)), about)


def with_availability(text: str) -> str:
    return changed(RYZEN, AVAILABILITY, f'<div id="availability"><span>{text}</span></div>')


def with_price_block(inner: str) -> str:
    start = RYZEN.index(CORE_PRICE_START)
    end = RYZEN.index(AVAILABILITY)
    return RYZEN[:start] + f'<div id="corePrice_feature_div">{inner}</div>\n  ' + RYZEN[end:]


def with_extra_row(label: str, value: str) -> str:
    return changed(RYZEN, "<tr><th>ASIN</th>", f"<tr><th>{label}</th><td>{value}</td></tr>\n      <tr><th>ASIN</th>")


def without_row(label: str) -> str:
    start = RYZEN.index(f"<tr><th>{label}</th>")
    return RYZEN[:start] + RYZEN[RYZEN.index("</tr>", start) + len("</tr>") :]


MAIN = '<span class="a-price priceToPay"><span class="a-offscreen">R$ 1.176,35</span></span>'


# R4 prices


def test_the_saved_page_gives_the_card_and_pix_prices() -> None:
    listing = listing_of(RYZEN)

    assert (listing.card_price, listing.pix_price) == (Money.of("1176.35"), Money.of("999.90"))
    assert (listing.source_id, listing.external_id, listing.url) == (SourceId("amazon-br"), ASIN, URL)
    assert listing.title == "Processador AMD Ryzen 5 7600, 6-Core, 12-Threads, 3.8GHz, AM5"
    assert listing.seen_at == LOADED_AT


def test_a_page_without_pix_text_has_no_pix_price() -> None:
    listing = listing_of(amazon_br_page("product_card_only"))

    assert (listing.card_price, listing.pix_price) == (Money.of("1176.35"), None)


def test_the_struck_out_price_the_instalments_and_the_menu_are_never_taken() -> None:
    listing = listing_of(RYZEN)

    taken = {listing.card_price, listing.pix_price}
    assert Money.of("1399.90") not in taken
    assert Money.of("117.63") not in taken
    assert Money.of("9.90") not in taken
    assert Money.of("901.90") not in taken


def test_the_prime_member_price_is_ignored_when_the_normal_price_is_there() -> None:
    listing = listing_of(RYZEN)

    assert Money.of("1050.00") not in {listing.card_price, listing.pix_price}


def test_a_page_whose_only_price_is_for_prime_members_has_no_price_and_fails() -> None:
    result = parse_product_page(loaded(amazon_br_page("product_prime_only")))

    assert_unreadable(result, "the main price is missing from an available product")


@pytest.mark.parametrize("programme", ["Assine e economize", "Compra recorrente"])
def test_a_subscribe_and_save_price_is_never_a_price(programme: str) -> None:
    html = with_price_block(
        f'<span class="a-price priceToPay"><span class="a-offscreen">R$ 900,00</span></span> <span>{programme}</span>'
    )

    unreadable(html, "the main price is missing")


def test_a_subscribe_and_save_block_beside_the_normal_price_is_ignored() -> None:
    html = with_price_block(
        f'<div>{MAIN}</div><div><span class="a-offscreen">R$ 900,00</span> Assine e economize</div>'
    )

    assert listing_of(html).card_price == Money.of("1176.35")


def test_the_same_amount_shown_twice_is_one_price() -> None:
    html = with_price_block(
        '<span class="a-price priceToPay"><span class="a-offscreen">R$ 1.176,35</span>'
        '<span aria-hidden="true">R$ 1.176,35</span></span>'
    )

    assert listing_of(html).card_price == Money.of("1176.35")


def test_two_different_main_prices_are_unreadable() -> None:
    html = with_price_block(
        f'{MAIN}<span class="a-price priceToPay"><span class="a-offscreen">R$ 1.180,00</span></span>'
    )

    unreadable(html, "different main prices")


def test_two_different_pix_prices_are_unreadable() -> None:
    html = with_price_block(f"{MAIN}<p>R$ 999,90 à vista no Pix</p><p>R$ 990,00 no Pix</p>")

    unreadable(html, "different PIX prices")


def test_a_pix_price_above_the_card_price_is_unreadable() -> None:
    html = with_price_block(f"{MAIN}<p>R$ 1.200,00 à vista no Pix</p>")

    unreadable(html, "PIX")


def test_a_1x_line_is_the_card_price() -> None:
    html = with_price_block(f"{MAIN}<p>1x de R$ 1.100,00</p><p>R$ 999,90 à vista no Pix</p>")

    listing = listing_of(html)
    assert (listing.card_price, listing.pix_price) == (Money.of("1100.00"), Money.of("999.90"))


def test_a_1x_line_above_the_regular_price_is_unreadable() -> None:
    unreadable(with_price_block(f"{MAIN}<p>1x R$ 1.300,00</p>"), "1x price is above")


def test_a_1x_line_below_the_pix_price_is_unreadable() -> None:
    unreadable(with_price_block(f"{MAIN}<p>R$ 999,90 à vista no Pix</p><p>1x R$ 500,00</p>"), "1x price is below")


def test_two_different_1x_lines_are_unreadable() -> None:
    unreadable(with_price_block(f"{MAIN}<p>1x R$ 1.100,00</p><p>1x R$ 1.110,00</p>"), "different 1x prices")


def test_a_pix_amount_is_never_computed_from_the_card_price() -> None:
    assert listing_of(amazon_br_page("product_card_only")).pix_price is None


def test_a_price_outside_the_price_block_is_not_taken() -> None:
    html = with_price_block("").replace(AVAILABILITY, f'<p class="a-price priceToPay">R$ 1.176,35</p>{AVAILABILITY}')

    unreadable(html, "the main price is missing")


def test_a_garbage_main_price_is_unreadable_and_never_a_guess() -> None:
    html = with_price_block('<span class="a-price priceToPay"><span class="a-offscreen">R$ abc</span></span>')

    unreadable(html, "the main price is missing")


# R5 stock


def test_in_stock_gives_unknown_stock() -> None:
    assert listing_of(RYZEN).stock is None


@pytest.mark.parametrize(
    "text", ["Em estoque", "Em estoque.", "Resta apenas 1 em estoque", "Restam apenas 3 em estoque."]
)
def test_an_in_stock_sign_is_unknown_stock_and_the_quantity_is_not_used(text: str) -> None:
    assert listing_of(with_availability(text)).stock is None


@pytest.mark.parametrize(
    "text", ["Indisponível no momento.", "Atualmente indisponível.", "Não disponível", "Produto indisponível"]
)
def test_an_out_of_stock_sign_gives_stock_zero_and_keeps_the_prices_that_are_shown(text: str) -> None:
    assert listing_of(with_availability(text)).stock == 0


def test_the_saved_out_of_stock_page_has_stock_zero_and_no_price() -> None:
    listing = listing_of(amazon_br_page("product_out_of_stock"))

    assert (listing.stock, listing.card_price, listing.pix_price) == (0, None, None)
    assert listing.seller == AMAZON


def test_an_out_of_stock_sign_wins_over_an_in_stock_sign() -> None:
    html = changed(
        RYZEN,
        AVAILABILITY,
        '<div id="availability"><span>Em estoque</span> <span>Indisponível no momento.</span></div>',
    )

    assert listing_of(html).stock == 0


@pytest.mark.parametrize("text", ["Disponível em 3 semanas", "Pré-venda", "Em breve", "Em estoque em 3 dias", ""])
def test_an_unknown_availability_text_is_unreadable(text: str) -> None:
    unreadable(with_availability(text), "availability")


def test_no_availability_element_is_unreadable() -> None:
    unreadable(changed(RYZEN, AVAILABILITY, ""), "availability")


# R6 seller


def test_amazon_itself_is_the_seller_amazon_br() -> None:
    assert listing_of(RYZEN).seller == AMAZON


@pytest.mark.parametrize(
    "text", ["Vendido e entregue por Amazon.com.br", "Enviado e vendido por Amazon", "Vendido por Amazon.com.br"]
)
def test_the_texts_of_amazon_selling_itself(text: str) -> None:
    html = changed(RYZEN, "Vendido e entregue por Amazon.com.br", text)

    assert listing_of(html).seller == AMAZON


def test_a_third_party_is_its_own_seller_with_its_merchant_id_and_name() -> None:
    listing = listing_of(amazon_br_page("product_third_party"))

    assert listing.seller == LOJA
    assert listing.external_id == ASIN


def test_a_third_party_listing_has_another_key_than_amazons() -> None:
    amazon, third_party = listing_of(RYZEN), listing_of(amazon_br_page("product_third_party"))

    assert amazon.key != third_party.key
    assert (amazon.key.source_id, amazon.key.external_id) == (third_party.key.source_id, third_party.key.external_id)
    assert amazon.key.seller_external_id != third_party.key.seller_external_id


def test_a_third_party_fulfilled_by_amazon_is_still_the_third_party() -> None:
    assert "entregue pela Amazon" in amazon_br_page("product_third_party")
    assert listing_of(amazon_br_page("product_third_party")).seller == LOJA


def test_a_page_naming_both_amazon_and_a_third_party_is_unreadable() -> None:
    html = changed(amazon_br_page("product_third_party"), "e entregue pela Amazon.", "e Vendido por Amazon.com.br")

    unreadable(html, "both Amazon and a third party")


@pytest.mark.parametrize(
    "link",
    [
        '<a id="sellerProfileTriggerId" href="/gp/aag/main?ie=UTF8">Loja Exemplo</a>',
        '<a id="sellerProfileTriggerId" href="/gp/aag/main?seller=abc">Loja Exemplo</a>',
        '<a id="sellerProfileTriggerId" href="/gp/aag/main?seller=A2EXAMPLE0001&amp;seller=A2EXAMPLE0002">Loja</a>',
        '<a id="sellerProfileTriggerId" href="/gp/aag/main?seller=A2EXAMPLE0001"></a>',
        '<a id="sellerProfileTriggerId" href="/gp/aag/main?seller=A2EXAMPLE0001">\ud83d</a>',
        '<a id="sellerProfileTriggerId" href="https://[broken/?seller=A2EXAMPLE0001">Loja Exemplo</a>',
    ],
)
def test_a_third_party_link_without_a_readable_id_or_name_is_unreadable(link: str) -> None:
    html = changed(
        amazon_br_page("product_third_party"),
        '<a id="sellerProfileTriggerId" href="/gp/aag/main?ie=UTF8&amp;seller=A2EXAMPLE0001">Loja Exemplo</a>',
        link,
    )

    unreadable(html, "seller")


def test_no_merchant_element_is_unreadable_and_names_the_field() -> None:
    unreadable(amazon_br_page("product_no_featured_offer"), "no merchant is shown")


def test_a_merchant_text_that_names_nobody_is_unreadable() -> None:
    unreadable(changed(RYZEN, "Vendido e entregue por Amazon.com.br", "Vendido por"), "no seller")


@pytest.mark.parametrize("text", ["Vendido por Amazon Warehouse", "Vendido por Amazonas Ltda"])
def test_another_name_beginning_with_amazon_is_not_amazon(text: str) -> None:
    unreadable(changed(RYZEN, "Vendido e entregue por Amazon.com.br", text), "no seller")


# R7 identifiers and condition


def test_the_saved_page_gives_its_codes() -> None:
    assert listing_of(RYZEN).identifiers == ListingIdentifiers(
        gtin="0730143314442", brand="AMD", model="100-100001015BOX", mpn="100-100001015BOX"
    )


def test_the_asin_is_never_a_code() -> None:
    identifiers = listing_of(RYZEN).identifiers

    assert ASIN not in (identifiers.gtin, identifiers.mpn, identifiers.model, identifiers.brand)
    assert listing_of(without_row("Número da peça")).identifiers.mpn is None


@pytest.mark.parametrize("label", ["GTIN", "Código de barras", "EAN"])
def test_a_barcode_label(label: str) -> None:
    html = changed(RYZEN, "<tr><th>EAN</th>", f"<tr><th>{label}</th>")

    assert listing_of(html).identifiers.gtin == "0730143314442"


@pytest.mark.parametrize("label", ["Part Number", "MPN", "Número da peça"])
def test_a_part_number_label(label: str) -> None:
    html = changed(RYZEN, "<tr><th>Número da peça</th>", f"<tr><th>{label}</th>")

    assert listing_of(html).identifiers.mpn == "100-100001015BOX"


def test_a_model_label_gives_the_model() -> None:
    html = changed(
        without_row("Número do modelo do item"),
        "<tr><th>ASIN</th>",
        "<tr><th>Modelo</th><td>Ryzen 5 7600</td></tr>\n<tr><th>ASIN</th>",
    )

    assert listing_of(html).identifiers.model == "Ryzen 5 7600"


@pytest.mark.parametrize("code", ["abc", "123", "07301433144421234", "R$ 1.176,35"])
def test_an_unreadable_barcode_is_none_and_not_an_error(code: str) -> None:
    html = changed(RYZEN, "<td>0730143314442</td>", f"<td>{code}</td>")

    assert listing_of(html).identifiers.gtin is None


@pytest.mark.parametrize("code", ["N/A", "-", "Nenhum"])
def test_a_placeholder_is_no_code(code: str) -> None:
    html = changed(RYZEN, "<tr><th>Marca</th><td>AMD</td>", f"<tr><th>Marca</th><td>{code}</td>")

    assert listing_of(html).identifiers.brand is None


def test_codes_outside_labelled_rows_are_not_taken() -> None:
    html = without_row("EAN").replace("Visite a loja da AMD", "Compatível com EAN: 0730143314442")

    assert listing_of(html).identifiers.gtin is None


def test_codes_of_a_recommended_product_are_not_taken() -> None:
    html = changed(
        without_row("EAN"),
        '<a href="/dp/B0CEXAMPL2/ref=sims_1">Processador Exemplo 2 R$ 901,90</a>',
        '<a href="/dp/B0CEXAMPL2/ref=sims_1">EAN: 0000000000017</a>',
    )

    assert listing_of(html).identifiers.gtin is None


def test_amazon_selling_is_new() -> None:
    assert listing_of(RYZEN).condition is Condition.NEW


def test_a_third_party_without_a_declaration_is_unknown() -> None:
    assert listing_of(amazon_br_page("product_third_party")).condition is Condition.UNKNOWN


def test_a_declared_new_condition_of_a_third_party_is_new() -> None:
    html = changed(
        amazon_br_page("product_third_party"),
        "<tr><th>ASIN</th>",
        "<tr><th>Condição</th><td>Novo</td></tr>\n      <tr><th>ASIN</th>",
    )

    assert listing_of(html).condition is Condition.NEW


def test_the_saved_used_page_is_used() -> None:
    assert listing_of(amazon_br_page("product_third_party_used")).condition is Condition.USED


@pytest.mark.parametrize(
    ("mark", "condition"),
    [
        ("Usado - Como Novo", Condition.USED),
        ("Recondicionado", Condition.REFURBISHED),
        ("Open box", Condition.USED),
    ],
)
def test_a_mark_in_the_title_wins_over_a_new_declaration(mark: str, condition: Condition) -> None:
    html = changed(RYZEN, "Ryzen 5 7600, 6-Core, 12-Threads, 3.8GHz, AM5</span>", f"Ryzen 5 7600 - {mark}</span>")
    html = changed(html, "<tr><th>ASIN</th>", "<tr><th>Condição</th><td>Novo</td></tr>\n<tr><th>ASIN</th>")

    assert listing_of(html).condition is condition


@pytest.mark.parametrize(("text", "limit"), [("Limite de 2 por cliente", 2), ("Limite de 5 por cliente", 5)])
def test_a_limit_per_customer(text: str, limit: int) -> None:
    html = changed(RYZEN, "<h2>Detalhes do produto</h2>", f"<h2>Detalhes do produto</h2><p>{text}</p>")

    assert listing_of(html).per_customer_limit == limit


def test_the_smallest_limit_wins() -> None:
    html = changed(
        RYZEN,
        "<h2>Detalhes do produto</h2>",
        "<h2>Detalhes do produto</h2><p>Limite de 5 por cliente</p><p>Limite de 2 por cliente</p>",
    )

    assert listing_of(html).per_customer_limit == 2


def test_no_limit_is_none() -> None:
    assert listing_of(RYZEN).per_customer_limit is None


# R8 gone, redirects, address


@pytest.mark.parametrize("status", [404, 410])
def test_http_404_and_410_are_gone(status: int) -> None:
    assert parse_product_page(loaded("", status=status)) == Ok(ListingGone())


@pytest.mark.parametrize("status", [200, 404, 410])
def test_the_saved_not_found_page_is_gone(status: int) -> None:
    assert parse_product_page(loaded(amazon_br_page("product_not_found"), status=status)) == Ok(ListingGone())


def test_the_not_found_text_after_a_redirect_to_another_path_is_unreadable() -> None:
    page = loaded(amazon_br_page("product_not_found"), final_url=f"{SITE}/gp/errors/404")

    assert_unreadable(parse_product_page(page))


def test_a_redirect_to_another_asin_is_unreadable() -> None:
    page = loaded(RYZEN, final_url=f"{SITE}/dp/B0CEXAMPL2")

    assert_unreadable(parse_product_page(page), "the address led to another product")


@pytest.mark.parametrize("final_url", ["https://www.example.com/dp/B0CXAMD760", f"{SITE}/", f"{SITE}/s?k=ryzen"])
def test_a_redirect_to_another_host_or_a_non_product_is_unreadable(final_url: str) -> None:
    assert_unreadable(parse_product_page(loaded(RYZEN, final_url=final_url)))


def test_a_redirect_that_only_changes_the_slug_is_the_same_product() -> None:
    page = loaded(RYZEN, final_url=f"{SITE}/Novo-Nome/dp/{ASIN}/ref=x")

    assert isinstance(parse_product_page(page), Ok)


def test_a_requested_address_that_is_no_product_is_unreadable() -> None:
    assert_unreadable(parse_product_page(loaded(RYZEN, url=f"{SITE}/s?k=x")), url=f"{SITE}/s?k=x")


def test_a_hidden_asin_that_differs_from_the_address_is_unreadable() -> None:
    html = changed(RYZEN, 'value="B0CXAMD760"', 'value="B0CEXAMPL2"')

    unreadable(html, "ASIN")


def test_a_page_without_the_hidden_asin_is_still_read() -> None:
    html = changed(RYZEN, '<input type="hidden" id="ASIN" name="ASIN" value="B0CXAMD760">', "")

    assert listing_of(html).external_id == ASIN


def test_a_missing_title_is_unreadable() -> None:
    unreadable(changed(RYZEN, 'id="productTitle"', 'id="other"'), "productTitle")


@pytest.mark.parametrize("html", ["", "<p>MARKER</p>", "<h1>MARKER</h1>"])
def test_a_page_that_is_no_product_page_is_unreadable_and_never_quoted(html: str) -> None:
    unreadable(html)


def test_a_half_emoji_in_the_title_counts_as_a_missing_title() -> None:
    html = changed(RYZEN, 'id="productTitle">Processador AMD Ryzen 5 7600, 6-Core', 'id="productTitle">\ud83d')

    unreadable(html, "productTitle")


def test_the_not_found_text_in_a_normal_product_is_not_gone() -> None:
    html = changed(RYZEN, "<h2>Detalhes do produto</h2>", "<h2>Detalhes do produto</h2><p>Visite a loja</p>")

    assert isinstance(listing_of(html), ObservedListing)


# R9 refresh with a known seller


def test_a_sold_out_page_with_no_seller_keeps_the_known_seller_with_stock_zero_and_no_price() -> None:
    listing = listing_of(amazon_br_page("product_sold_out_no_seller"), LOJA)

    assert (listing.seller, listing.stock, listing.card_price, listing.pix_price) == (LOJA, 0, None, None)
    assert listing.external_id == ASIN


def test_the_same_page_without_a_known_listing_is_unreadable() -> None:
    unreadable(amazon_br_page("product_sold_out_no_seller"), "no merchant is shown")


def test_the_known_seller_is_not_used_when_the_page_names_a_seller() -> None:
    assert listing_of(RYZEN, LOJA).seller == AMAZON
    assert listing_of(amazon_br_page("product_third_party"), AMAZON).seller == LOJA


def test_the_known_seller_is_not_used_when_the_product_is_available_and_names_no_seller() -> None:
    unreadable_page = changed(RYZEN, '<div id="merchant-info">Vendido e entregue por Amazon.com.br</div>', "")

    assert_unreadable(parse_product_page(loaded(unreadable_page), LOJA), "no merchant is shown")


def test_a_page_with_no_featured_offer_stays_unreadable_even_for_a_known_seller() -> None:
    assert_unreadable(parse_product_page(loaded(amazon_br_page("product_no_featured_offer")), LOJA), "merchant")


# Fail safe


def test_a_failure_never_quotes_the_page_text() -> None:
    result = parse_product_page(loaded(changed(RYZEN, "Em estoque", "MARKER texto novo")))

    assert_unreadable(result)


def test_the_parser_gives_one_failure_kind_for_all_damage() -> None:
    for html in ("", "<p>x</p>", changed(RYZEN, 'id="productTitle"', 'id="x"')):
        result = parse_product_page(loaded(html))
        assert isinstance(result, Err)
        assert result.error.kind is FailureKind.UNREADABLE
