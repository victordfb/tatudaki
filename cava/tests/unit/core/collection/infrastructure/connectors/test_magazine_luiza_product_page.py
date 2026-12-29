from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_product_page import (
    parse_product_page,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import changed, magazine_luiza_page

LOADED_AT = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.magazineluiza.com.br"
CODE = "ghe0ba2bj1"
URL = f"{SITE}/p/{CODE}/"
RYZEN = magazine_luiza_page("product_ryzen_5_7600")
MAGALU = Seller("magazine-luiza", "Magazine Luiza")
LOJA = Seller("loja-exemplo", "Loja Exemplo")
TITLE = "Processador AMD Ryzen 5 7600, 6-Core, 12-Threads, 3.8GHz, AM5"
SELLER_INFO = '<div data-testid="seller-info">Vendido e entregue por Magalu</div>'
THIRD_PARTY_INFO = (
    '<div data-testid="seller-info">Vendido por <a data-testid="seller-link" href="/lojista/loja-exemplo/">'
    "Loja Exemplo</a> e entregue por Magalu.</div>"
)
BUY_BOX = '<div data-testid="mod-buybox"><p>Restam 3 unidades</p><button>Adicionar à sacola</button></div>'
PRICE_START = '<div data-testid="mod-productprice">'
MAIN = '<span data-testid="price-value">R$ 1.176,35</span>'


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


def with_title(text: str, base: str = RYZEN) -> str:
    return changed(
        base,
        f'<h1 data-testid="heading-product-title">{TITLE}</h1>',
        f'<h1 data-testid="heading-product-title">{text}</h1>',
    )


def with_buy_box(inner: str) -> str:
    return changed(RYZEN, BUY_BOX, f'<div data-testid="mod-buybox">{inner}</div>')


def with_price_block(inner: str, base: str = RYZEN) -> str:
    start = base.index(PRICE_START)
    end = base.index('<div data-testid="mod-buybox">')
    return base[:start] + f"{PRICE_START}{inner}</div>\n  " + base[end:]


def with_seller_info(inner: str, base: str = RYZEN) -> str:
    return changed(base, SELLER_INFO, f'<div data-testid="seller-info">{inner}</div>')


def with_extra_row(label: str, value: str, base: str = RYZEN) -> str:
    return changed(base, "<tr><th>EAN</th>", f"<tr><th>{label}</th><td>{value}</td></tr>\n      <tr><th>EAN</th>")


def without_row(label: str) -> str:
    start = RYZEN.index(f"<tr><th>{label}</th>")
    return RYZEN[:start] + RYZEN[RYZEN.index("</tr>", start) + len("</tr>") :]


# R5 prices


def test_the_saved_page_gives_the_card_and_pix_prices() -> None:
    listing = listing_of(RYZEN)

    assert (listing.card_price, listing.pix_price) == (Money.of("1176.35"), Money.of("999.90"))
    assert (listing.source_id, listing.external_id, listing.url) == (SourceId("magazine-luiza"), CODE, URL)
    assert listing.title == TITLE
    assert listing.seen_at == LOADED_AT


def test_a_page_without_pix_text_has_no_pix_price() -> None:
    listing = listing_of(magazine_luiza_page("product_card_only"))

    assert (listing.card_price, listing.pix_price) == (Money.of("1176.35"), None)


def test_the_struck_out_price_the_instalments_the_menu_and_the_recommendations_are_never_taken() -> None:
    listing = listing_of(RYZEN)

    taken = {listing.card_price, listing.pix_price}
    for amount in ("1399.90", "117.63", "9.90", "901.90", "902.90"):
        assert Money.of(amount) not in taken


@pytest.mark.parametrize("programme", ["Clube Magalu", "Cartão Magalu", "assinantes", "para membros", "Magalu Plus"])
def test_a_member_or_store_card_price_next_to_the_normal_price_is_ignored(programme: str) -> None:
    html = with_price_block(f"<div>{MAIN}<p>R$ 999,90 à vista no Pix</p></div><div>R$ 900,00 {programme}</div>")

    listing = listing_of(html)
    assert (listing.card_price, listing.pix_price) == (Money.of("1176.35"), Money.of("999.90"))


def test_the_saved_member_price_next_to_the_normal_price_is_ignored() -> None:
    assert Money.of("1050.00") not in {listing_of(RYZEN).card_price, listing_of(RYZEN).pix_price}


def test_a_page_whose_only_price_is_a_member_price_has_no_price_and_fails() -> None:
    result = parse_product_page(loaded(magazine_luiza_page("product_member_only")))

    assert_unreadable(result, "the main price is missing from an available product")


@pytest.mark.parametrize("programme", ["Clube Magalu", "Cartão Magalu", "para assinantes"])
def test_a_member_pix_price_is_never_a_price(programme: str) -> None:
    html = with_price_block(f"<div><p>R$ 900,00 à vista no Pix {programme}</p></div>")

    unreadable(html, "the main price is missing")


def test_the_same_amount_shown_twice_is_one_price() -> None:
    html = with_price_block(
        '<span data-testid="price-value">R$ 1.176,35</span><span data-testid="price-value">R$ 1.176,35</span>'
    )

    assert listing_of(html).card_price == Money.of("1176.35")


def test_two_different_main_prices_are_unreadable() -> None:
    html = with_price_block(f'{MAIN}<span data-testid="price-value">R$ 1.180,00</span>')

    unreadable(html, "different main prices")


def test_two_different_pix_prices_are_unreadable() -> None:
    html = with_price_block(f"{MAIN}<p>R$ 999,90 à vista no Pix</p><p>R$ 990,00 no Pix</p>")

    unreadable(html, "different PIX prices")


def test_a_pix_price_above_the_card_price_is_unreadable() -> None:
    unreadable(with_price_block(f"{MAIN}<p>R$ 1.200,00 à vista no Pix</p>"), "PIX")


@pytest.mark.parametrize("text", ["R$ 999,90 no Pix", "R$ 999,90 à vista no Pix", "R$ 999,90 a vista no PIX"])
def test_the_pix_line_spellings(text: str) -> None:
    assert listing_of(with_price_block(f"{MAIN}<p>{text}</p>")).pix_price == Money.of("999.90")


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


def test_a_pix_amount_is_never_computed_from_a_discount_percentage() -> None:
    html = with_price_block(f"{MAIN}<p>10% de desconto no Pix</p>")

    assert listing_of(html).pix_price is None
    assert listing_of(magazine_luiza_page("product_card_only")).pix_price is None


def test_a_price_outside_the_price_block_is_not_taken() -> None:
    html = with_price_block("").replace(BUY_BOX, f'<span data-testid="price-value">R$ 1.176,35</span>{BUY_BOX}')

    unreadable(html, "the main price is missing")


def test_a_struck_out_price_is_never_the_main_price() -> None:
    html = with_price_block('<s><span data-testid="price-value">R$ 1.399,90</span></s>')

    unreadable(html, "the main price is missing")


def test_an_available_product_with_a_pix_price_only_is_read() -> None:
    listing = listing_of(with_price_block("<p>R$ 999,90 à vista no Pix</p>"))

    assert (listing.card_price, listing.pix_price) == (None, Money.of("999.90"))


@pytest.mark.parametrize("amount", ["R$ abc", "R$ 1.17x,35", "R$ ,35", ""])
def test_a_garbage_main_price_is_unreadable_and_never_a_guess(amount: str) -> None:
    html = with_price_block(f'<span data-testid="price-value">{amount}</span>')

    unreadable(html, "the main price is missing")


# R7 stock


def test_in_stock_gives_unknown_stock() -> None:
    assert listing_of(RYZEN).stock is None


@pytest.mark.parametrize("button", ["Adicionar à sacola", "Comprar", "Comprar agora"])
def test_a_buy_button_is_an_in_stock_sign_and_the_quantity_is_not_used(button: str) -> None:
    html = with_buy_box(f"<p>Restam 3 unidades</p><button>{button}</button>")

    assert listing_of(html).stock is None


@pytest.mark.parametrize(
    "text", ["Produto indisponível", "Indisponível", "Esgotado", "Avise-me quando chegar", "Produto Indisponivel"]
)
def test_an_out_of_stock_sign_gives_stock_zero_even_with_a_buy_button(text: str) -> None:
    html = with_buy_box(f"<p>{text}</p><button>Adicionar à sacola</button>")

    assert listing_of(html).stock == 0


def test_an_element_marked_out_of_stock_gives_stock_zero_and_wins_over_the_buy_button() -> None:
    html = changed(RYZEN, BUY_BOX, f'<div data-testid="out-of-stock"></div>{BUY_BOX}')

    assert listing_of(html).stock == 0


def test_a_sold_out_page_keeps_the_prices_that_are_still_shown() -> None:
    html = with_buy_box("<p>Esgotado</p>")

    listing = listing_of(html)
    assert (listing.stock, listing.card_price, listing.pix_price) == (0, Money.of("1176.35"), Money.of("999.90"))


def test_the_saved_out_of_stock_page_has_stock_zero_and_no_price() -> None:
    listing = listing_of(magazine_luiza_page("product_out_of_stock"))

    assert (listing.stock, listing.card_price, listing.pix_price) == (0, None, None)
    assert listing.seller == MAGALU


@pytest.mark.parametrize(
    "inner", ["<p>Em breve</p>", "<p>Pré-venda</p>", "<p>Restam 3 unidades</p>", "", "<button>Ver opções</button>"]
)
def test_an_unknown_availability_is_unreadable(inner: str) -> None:
    unreadable(with_buy_box(inner), "availability")


def test_no_buy_box_is_unreadable() -> None:
    unreadable(changed(RYZEN, BUY_BOX, ""), "availability")


def test_a_buy_button_outside_the_buy_box_is_not_a_sign() -> None:
    unreadable(changed(RYZEN, BUY_BOX, "<button>Adicionar à sacola</button>"), "availability")


def test_an_out_of_stock_text_outside_the_buy_box_is_not_a_sign() -> None:
    html = changed(RYZEN, "<h2>Ficha técnica</h2>", "<h2>Ficha técnica</h2><p>Esgotado</p>")

    assert listing_of(html).stock is None


# R4 seller


def test_magazine_luiza_itself_is_the_seller_magazine_luiza() -> None:
    assert listing_of(RYZEN).seller == MAGALU


@pytest.mark.parametrize(
    "text",
    [
        "Vendido e entregue por Magalu",
        "Vendido e entregue por Magalu.",
        "Vendido por Magalu",
        "Vendido por Magazine Luiza",
        "Vendido e entregue por Magazine Luiza",
        "VENDIDO E ENTREGUE POR MAGALU",
    ],
)
def test_the_texts_of_magazine_luiza_selling_itself(text: str) -> None:
    assert listing_of(with_seller_info(text)).seller == MAGALU


def test_a_third_party_is_its_own_seller_with_its_store_slug_and_name() -> None:
    listing = listing_of(magazine_luiza_page("product_third_party"))

    assert listing.seller == LOJA
    assert listing.external_id == CODE


def test_a_third_party_listing_has_another_key_than_magazine_luizas() -> None:
    magalu, third_party = listing_of(RYZEN), listing_of(magazine_luiza_page("product_third_party"))

    assert magalu.key != third_party.key
    assert (magalu.key.source_id, magalu.key.external_id) == (third_party.key.source_id, third_party.key.external_id)
    assert magalu.key.seller_external_id != third_party.key.seller_external_id


def test_a_third_party_delivered_by_magalu_is_still_the_third_party() -> None:
    assert "e entregue por Magalu" in magazine_luiza_page("product_third_party")
    assert listing_of(magazine_luiza_page("product_third_party")).seller == LOJA


def test_a_seller_slug_is_lower_cased() -> None:
    html = with_seller_info('Vendido por <a data-testid="seller-link" href="/lojista/Loja-Exemplo/">Loja Exemplo</a>')

    assert listing_of(html).seller == LOJA


def test_a_name_that_merely_starts_with_magalu_is_a_third_party() -> None:
    html = with_seller_info(
        'Vendido por <a data-testid="seller-link" href="/lojista/magalu-importados/">Magalu Importados Ltda</a>'
    )

    assert listing_of(html).seller == Seller("magalu-importados", "Magalu Importados Ltda")


@pytest.mark.parametrize("text", ["Vendido por Magalu Importados Ltda", "Vendido por Magazine Luizas", "Vendido por"])
def test_a_text_that_names_nobody_known_is_unreadable(text: str) -> None:
    unreadable(with_seller_info(text), "no seller")


@pytest.mark.parametrize("slug", ["magazineluiza", "magalu"])
def test_a_link_to_the_own_store_of_magalu_is_magalu_itself(slug: str) -> None:
    html = with_seller_info(f'Vendido por <a data-testid="seller-link" href="/lojista/{slug}/">Magalu</a>')

    assert listing_of(html).seller == MAGALU


def test_a_page_naming_both_magalu_and_a_third_party_is_unreadable() -> None:
    html = with_seller_info(
        'Vendido e entregue por Magalu <a data-testid="seller-link" href="/lojista/loja-exemplo/">Loja Exemplo</a>'
    )

    unreadable(html, "both Magazine Luiza and a third party")


@pytest.mark.parametrize(
    "link",
    [
        '<a data-testid="seller-link" href="/lojista/">Loja Exemplo</a>',
        '<a data-testid="seller-link" href="/vendedor/loja-exemplo/">Loja Exemplo</a>',
        '<a data-testid="seller-link" href="">Loja Exemplo</a>',
        '<a data-testid="seller-link">Loja Exemplo</a>',
        '<a data-testid="seller-link" href="/lojista/a/b/">Loja Exemplo</a>',
        '<a data-testid="seller-link" href="/lojista/loja-exemplo/"></a>',
        '<a data-testid="seller-link" href="/lojista/loja-exemplo/">\ud83d</a>',
        '<a data-testid="seller-link" href="https://[broken/lojista/loja-exemplo/">Loja Exemplo</a>',
    ],
)
def test_a_third_party_link_without_a_readable_id_or_name_is_unreadable(link: str) -> None:
    unreadable(with_seller_info(f"Vendido por {link}"), "seller")


def test_no_seller_element_is_unreadable_and_names_the_field() -> None:
    unreadable(magazine_luiza_page("product_no_seller"), "no seller is shown")


def test_a_seller_element_that_is_empty_is_unreadable() -> None:
    unreadable(with_seller_info(""), "no seller")


# R8 identifiers


def test_the_saved_page_gives_its_codes() -> None:
    assert listing_of(RYZEN).identifiers == ListingIdentifiers(
        gtin="0730143314442", brand="AMD", model="100-100001015BOX", mpn="100-100001015BOX"
    )


def test_the_own_product_code_of_magalu_is_never_a_code() -> None:
    identifiers = listing_of(RYZEN).identifiers

    assert "Código 238980500" in RYZEN
    for code in ("238980500", CODE):
        assert code not in (identifiers.gtin, identifiers.mpn, identifiers.model, identifiers.brand)


def test_the_own_code_is_not_a_code_even_without_the_labelled_rows() -> None:
    html = changed(
        RYZEN,
        "<tr><th>Marca</th><td>AMD</td></tr>",
        "",
    )
    for label in ("Part Number", "Modelo", "EAN"):
        html = html.replace(f"<tr><th>{label}</th>", f"<tr><th>Outro {label}</th>")

    assert listing_of(html).identifiers == ListingIdentifiers()


@pytest.mark.parametrize("label", ["GTIN", "Código de barras", "EAN"])
def test_a_barcode_label(label: str) -> None:
    html = changed(RYZEN, "<tr><th>EAN</th>", f"<tr><th>{label}</th>")

    assert listing_of(html).identifiers.gtin == "0730143314442"


@pytest.mark.parametrize("label", ["Part Number", "MPN", "Número da peça"])
def test_a_part_number_label(label: str) -> None:
    html = changed(RYZEN, "<tr><th>Part Number</th>", f"<tr><th>{label}</th>")

    assert listing_of(html).identifiers.mpn == "100-100001015BOX"


def test_a_model_number_label_gives_the_model() -> None:
    html = changed(
        RYZEN, "<tr><th>Modelo</th><td>100-100001015BOX</td>", "<tr><th>Número do modelo</th><td>Ryzen 5 7600</td>"
    )

    assert listing_of(html).identifiers.model == "Ryzen 5 7600"


@pytest.mark.parametrize("code", ["abc", "1234567", "07301433144421234", "R$ 1.176,35", ""])
def test_an_unreadable_barcode_is_none_and_not_an_error(code: str) -> None:
    html = changed(RYZEN, "<td>0730143314442</td>", f"<td>{code}</td>")

    assert listing_of(html).identifiers.gtin is None


@pytest.mark.parametrize("barcode", ["12345678", "07301433144421"])
def test_the_barcode_length_bounds_are_accepted(barcode: str) -> None:
    html = changed(RYZEN, "<td>0730143314442</td>", f"<td>{barcode}</td>")

    assert listing_of(html).identifiers.gtin == barcode


@pytest.mark.parametrize("code", ["N/A", "n/a", "-", "Nenhum"])
def test_a_placeholder_is_no_code(code: str) -> None:
    html = changed(RYZEN, "<tr><th>Marca</th><td>AMD</td>", f"<tr><th>Marca</th><td>{code}</td>")

    assert listing_of(html).identifiers.brand is None


def test_codes_outside_labelled_rows_are_not_taken() -> None:
    html = without_row("EAN").replace("<p>Código 238980500</p>", "<p>Compatível com EAN: 0730143314442</p>")

    assert listing_of(html).identifiers.gtin is None


def test_codes_of_a_recommended_product_are_not_taken() -> None:
    html = changed(
        without_row("EAN"),
        '<a href="/processador-exemplo-2/p/kc5de7e3gb/in/proc/">Processador Exemplo 2 R$ 901,90</a>',
        '<a href="/processador-exemplo-2/p/kc5de7e3gb/in/proc/">EAN: 0000000000017</a>',
    )

    assert listing_of(html).identifiers.gtin is None


# R9 condition and R10 limit


def test_magazine_luiza_selling_is_new() -> None:
    assert listing_of(RYZEN).condition is Condition.NEW


def test_a_third_party_without_a_declaration_is_unknown() -> None:
    assert listing_of(magazine_luiza_page("product_third_party")).condition is Condition.UNKNOWN


def test_a_declared_new_condition_of_a_third_party_is_new() -> None:
    html = with_extra_row("Condição", "Novo", magazine_luiza_page("product_third_party"))

    assert listing_of(html).condition is Condition.NEW


def test_the_saved_used_page_is_used_and_from_a_third_party() -> None:
    listing = listing_of(magazine_luiza_page("product_third_party_used"))

    assert (listing.condition, listing.seller) == (Condition.USED, LOJA)


@pytest.mark.parametrize(
    ("mark", "condition"),
    [
        ("Usado - Como Novo", Condition.USED),
        ("Seminovo", Condition.USED),
        ("Recondicionado", Condition.REFURBISHED),
        ("Open box", Condition.USED),
    ],
)
def test_a_mark_in_the_title_wins_over_a_new_declaration(mark: str, condition: Condition) -> None:
    html = with_extra_row("Condição", "Novo", with_title(f"Ryzen 5 7600 - {mark}"))

    assert listing_of(html).condition is condition


@pytest.mark.parametrize(("text", "limit"), [("Limite de 2 unidades por CPF", 2), ("Limite de 5 por cliente", 5)])
def test_a_limit_per_customer(text: str, limit: int) -> None:
    html = changed(RYZEN, "<h2>Ficha técnica</h2>", f"<h2>Ficha técnica</h2><p>{text}</p>")

    assert listing_of(html).per_customer_limit == limit


def test_the_smallest_limit_wins() -> None:
    html = changed(
        RYZEN,
        "<h2>Ficha técnica</h2>",
        "<h2>Ficha técnica</h2><p>Limite de 5 por cliente</p><p>Limite de 2 unidades por CPF</p>",
    )

    assert listing_of(html).per_customer_limit == 2


def test_no_limit_is_none() -> None:
    assert listing_of(RYZEN).per_customer_limit is None


# R11 gone, redirects, address


@pytest.mark.parametrize("status", [404, 410])
def test_http_404_and_410_are_gone(status: int) -> None:
    assert parse_product_page(loaded("", status=status)) == Ok(ListingGone())


@pytest.mark.parametrize("status", [200, 404, 410])
def test_the_saved_not_found_page_is_gone(status: int) -> None:
    assert parse_product_page(loaded(magazine_luiza_page("product_not_found"), status=status)) == Ok(ListingGone())


def test_the_not_found_page_is_gone_at_the_same_address_with_or_without_a_trailing_slash() -> None:
    page = loaded(magazine_luiza_page("product_not_found"), url=f"{SITE}/p/{CODE}", final_url=f"{SITE}/p/{CODE}/")

    assert parse_product_page(page) == Ok(ListingGone())


@pytest.mark.parametrize("text", ["Página não encontrada", "Produto não encontrado", "Não encontramos esta página"])
def test_the_not_found_texts(text: str) -> None:
    html = f"<main><h1>{text}</h1></main>"

    assert parse_product_page(loaded(html)) == Ok(ListingGone())


def test_the_not_found_text_after_a_redirect_to_another_path_is_unreadable() -> None:
    page = loaded(magazine_luiza_page("product_not_found"), final_url=f"{SITE}/p/{CODE}/erro/")

    assert_unreadable(parse_product_page(page))


def test_a_redirect_to_another_code_is_unreadable() -> None:
    page = loaded(RYZEN, final_url=f"{SITE}/p/kc5de7e3gb/")

    assert_unreadable(parse_product_page(page), "the address led to another product")


@pytest.mark.parametrize(
    "final_url",
    [f"https://www.example.com/p/{CODE}/", f"{SITE}/", f"{SITE}/busca/ryzen/", f"{SITE}/lojista/loja-exemplo/"],
)
def test_a_redirect_to_another_host_or_a_non_product_is_unreadable(final_url: str) -> None:
    assert_unreadable(parse_product_page(loaded(RYZEN, final_url=final_url)))


def test_a_redirect_that_only_changes_the_slug_is_the_same_product() -> None:
    page = loaded(RYZEN, final_url=f"{SITE}/novo-nome/p/{CODE}/in/proc/")

    assert isinstance(parse_product_page(page), Ok)


def test_a_requested_address_that_is_no_product_is_unreadable() -> None:
    assert_unreadable(parse_product_page(loaded(RYZEN, url=f"{SITE}/busca/x/")), url=f"{SITE}/busca/x/")


def test_a_missing_title_is_unreadable() -> None:
    unreadable(changed(RYZEN, 'data-testid="heading-product-title"', 'data-testid="other"'), "title")


def test_an_empty_title_is_unreadable() -> None:
    unreadable(with_title(""), "title")


@pytest.mark.parametrize("html", ["", "<p>MARKER</p>", "<h1>MARKER</h1>"])
def test_a_page_that_is_no_product_page_is_unreadable_and_never_quoted(html: str) -> None:
    unreadable(html)


def test_a_half_emoji_in_the_title_counts_as_a_missing_title() -> None:
    unreadable(with_title("\ud83d"), "title")


def test_the_not_found_text_in_a_normal_product_is_not_gone() -> None:
    html = changed(RYZEN, "<h2>Ficha técnica</h2>", "<h2>Ficha técnica</h2><p>Visite a loja</p>")

    assert isinstance(listing_of(html), ObservedListing)


def test_a_not_found_text_in_the_navigation_of_a_normal_product_is_not_gone() -> None:
    html = changed(RYZEN, '<a href="/mais-vendidos/">Mais vendidos</a>', '<a href="/x/">Página não encontrada</a>')

    assert isinstance(listing_of(html), ObservedListing)


# Refresh with a known seller (D9)


def test_a_sold_out_page_with_no_seller_keeps_the_known_seller_with_stock_zero_and_no_price() -> None:
    listing = listing_of(magazine_luiza_page("product_sold_out_no_seller"), LOJA)

    assert (listing.seller, listing.stock, listing.card_price, listing.pix_price) == (LOJA, 0, None, None)
    assert listing.external_id == CODE


def test_the_same_page_without_a_known_listing_is_unreadable() -> None:
    unreadable(magazine_luiza_page("product_sold_out_no_seller"), "no seller is shown")


def test_the_known_seller_is_not_used_when_the_page_names_a_seller() -> None:
    assert listing_of(RYZEN, LOJA).seller == MAGALU
    assert listing_of(magazine_luiza_page("product_third_party"), MAGALU).seller == LOJA


def test_the_known_seller_is_not_used_when_a_sold_out_page_names_a_seller() -> None:
    assert listing_of(with_buy_box("<p>Esgotado</p>"), LOJA).seller == MAGALU


def test_the_known_seller_is_not_used_when_the_product_is_available_and_names_no_seller() -> None:
    assert_unreadable(parse_product_page(loaded(magazine_luiza_page("product_no_seller")), LOJA), "no seller is shown")


def test_a_known_seller_does_not_rescue_a_contradictory_seller_text() -> None:
    html = with_buy_box("<p>Esgotado</p>")
    html = with_seller_info(
        'Vendido e entregue por Magalu <a data-testid="seller-link" href="/lojista/loja-exemplo/">Loja Exemplo</a>',
        html,
    )

    assert_unreadable(parse_product_page(loaded(html), LOJA), "both")


# Fail safe


def test_a_failure_never_quotes_the_page_text() -> None:
    result = parse_product_page(loaded(changed(RYZEN, "Adicionar à sacola", "MARKER texto novo")))

    assert_unreadable(result)


def test_the_parser_gives_one_failure_kind_for_all_damage() -> None:
    for html in ("", "<p>x</p>", changed(RYZEN, 'data-testid="heading-product-title"', 'data-testid="x"')):
        result = parse_product_page(loaded(html))
        assert isinstance(result, Err)
        assert result.error.kind is FailureKind.UNREADABLE


def test_a_listing_that_cannot_be_valid_is_one_unreadable_failure_that_never_quotes_the_page() -> None:
    html = with_price_block('<span data-testid="price-value">R$ 0,00</span><p>MARKER</p>')

    result = parse_product_page(loaded(html))

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE
    assert "MARKER" not in result.error.detail
