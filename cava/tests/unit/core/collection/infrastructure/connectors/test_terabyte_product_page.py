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
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_product_page import parse_product_page
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import changed, terabyte_page

LOADED_AT = datetime(2026, 12, 27, 11, 0, tzinfo=BUSINESS_TIME_ZONE)
SITE = "https://www.terabyteshop.com.br"
RYZEN_URL = f"{SITE}/produto/21621/processador-amd-ryzen-5-7600"
CARD_ONLY_URL = f"{SITE}/produto/21700/fonte-exemplo-850w"
UNAVAILABLE_URL = f"{SITE}/produto/21800/memoria-exemplo-16gb"
RYZEN = terabyte_page("product_ryzen_5_7600")
CARD_ONLY = terabyte_page("product_card_only")
UNAVAILABLE = terabyte_page("product_unavailable")
NOT_FOUND = terabyte_page("product_not_found")
TITLE = "Processador AMD Ryzen 5 7600, 3.8GHz, 6-Core, 12-Threads, AM5, 100-100001015BOX"
CARD, PIX = Money.of("1149.90"), Money.of("977.42")

PIX_TEXT = "à vista com 15% de desconto no PIX"
CARD_TEXT = "R$ 1.149,90 no cartão"
CARD_ONLY_TEXT = "1x de R$ 899,00 no cartão"
SOLD_BY = "Vendido e entregue por <strong>Terabyte</strong>"
MODEL_LABEL = "<b>Modelo:</b> Ryzen 5 7600"
JSON_LD_START = '<script type="application/ld+json">'
JSON_LD = RYZEN[RYZEN.index(JSON_LD_START) : RYZEN.index("</script>") + len("</script>")]
HALF_EMOJI = "\ud83d"
MISSING = object()

type Path = tuple[str, ...]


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
    """The page without the paragraphs between its old price and its club price."""
    return re.sub(r"<p>De: <del>.*?Membro do clube[^<]*</p>", "", html, flags=re.DOTALL)


def with_only_these_prices(own_text: str) -> str:
    return showing(without_prices(RYZEN), own_text)


def structured(html: str) -> tuple[dict[str, Any], Callable[[Any], str]]:
    """The JSON-LD of the page, and a function that puts another JSON in its place."""
    begin = html.index(JSON_LD_START) + len(JSON_LD_START)
    end = html.index("</script>", begin)
    return json.loads(html[begin:end]), lambda data: html[:begin] + json.dumps(data) + html[end:]


def with_field(path: Path, value: object, html: str = RYZEN) -> str:
    data, put_back = structured(html)
    parent = data
    for key in path[:-1]:
        parent = parent[key]
    if value is MISSING:
        del parent[path[-1]]
    else:
        parent[path[-1]] = value
    return put_back(data)


def without_codes(own_text: str = "sem códigos") -> str:
    html = changed(RYZEN, MODEL_LABEL, "")
    for code in ("gtin13", "mpn", "brand"):
        html = with_field((code,), MISSING, html)
    return showing(html, own_text)


# R1: product page


def test_the_saved_page_of_the_ryzen() -> None:
    # The whole listing is compared, so none of the misleading values below was used.
    assert seen(RYZEN) == ObservedListing(
        source_id=SourceId("terabyte"),
        external_id="21621",
        seller=Seller("terabyte", "Terabyte"),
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


@pytest.mark.parametrize(
    "text",
    [
        "<del>R$ 1.399,90</del>",
        "12x de R$ 95,83",
        "clube paga R$ 929,90 no PIX",
        "R$ 172,48 de desconto no PIX",
        "R$ 799,90 à vista no PIX",
        "1x de R$ 859,90 no cartão",
        "Esgotado",
        "limite de 1 por CPF",
        "Vendido por Outra Loja",
    ],
)
def test_the_saved_page_has_the_misleading_values_it_must_have(text: str) -> None:
    assert text in re.sub("</?b>", "", RYZEN)


def test_the_saved_card_only_page() -> None:
    listing = seen(CARD_ONLY, CARD_ONLY_URL)

    assert "PIX" not in CARD_ONLY[CARD_ONLY.index("<main>") : CARD_ONLY.index("</main>")]
    assert (listing.external_id, listing.stock) == ("21700", None)
    assert (listing.card_price, listing.pix_price) == (Money.of("899.00"), None)


@pytest.mark.parametrize("price", [CARD_ONLY_TEXT, "R$ 899,00 no cartão"])
@pytest.mark.parametrize("place", ["{price}</p><p>{promise}", "{promise}</p><p>{price}", "{price} {promise}"])
def test_a_pix_discount_without_an_amount_gives_no_pix_price(price: str, place: str) -> None:
    text = place.format(price=price, promise="15% de desconto no PIX")

    assert seen(changed(CARD_ONLY, CARD_ONLY_TEXT, text), CARD_ONLY_URL) == seen(CARD_ONLY, CARD_ONLY_URL)


@pytest.mark.parametrize("text", ["1x de R$ 899,00", "R$ 899,00 no cartão", "R$ 899,00</p><p>no cartão"])
def test_the_card_price_is_read_from_both_forms(text: str) -> None:
    listing = seen(changed(CARD_ONLY, CARD_ONLY_TEXT, text), CARD_ONLY_URL)

    assert (listing.card_price, listing.pix_price) == (Money.of("899.00"), None)


@pytest.mark.parametrize("line", ["1x de R$ 1.099,90", "ou <b>1x</b> de <b>R$&nbsp;1.099,90</b> no cartão"])
def test_a_lower_1x_price_wins_over_the_regular_card_price(line: str) -> None:
    listing = seen(showing(RYZEN, line))

    assert (listing.card_price, listing.pix_price) == (Money.of("1099.90"), PIX)


@pytest.mark.parametrize("amount", ["977,42", "1.149,90"])
def test_a_1x_price_may_equal_the_pix_or_the_regular_price(amount: str) -> None:
    expected = Money.of(amount.replace(".", "").replace(",", "."))

    assert seen(showing(RYZEN, f"1x de R$ {amount}")).card_price == expected


def test_with_only_a_pix_price_the_card_price_is_missing() -> None:
    listing = seen(changed(RYZEN, CARD_TEXT, ""))

    assert (listing.card_price, listing.pix_price) == (None, PIX)


@pytest.mark.parametrize(
    "text",
    [
        "Preço sob consulta",
        "R$ 1.149,90",
        "<del>R$ 1.399,90 no cartão</del>",
        "12x de R$ 95,83 no cartão",
        "R$ 0,00 no PIX",
        "R$ 1.000.000.000,00 no PIX",
        "R$ 929,90 no PIX para o clube",
        "R$ 929,90 no PIX para assinantes",
        "Membros: R$ 929,90 no PIX",
        "VIP: 1x de R$ 929,90 no cartão",
        "R$ 977,42 à vista no boleto",
        '<a href="/produto/1/outro">R$ 977,42 no PIX</a>',
    ],
)
def test_an_available_product_without_a_readable_price_is_unreadable(text: str) -> None:
    assert "price" in problem(loaded(with_only_these_prices(text)))


def test_an_instalment_after_sem_juros_is_not_the_card_price() -> None:
    """D5: never an instalment. No usable price is left, so the read must fail."""
    problem(loaded(with_only_these_prices("R$ 1.149,90 em até 12x sem juros de R$ 95,83 no cartão")))


@pytest.mark.parametrize(
    "text",
    [
        "12x sem juros de R$ 95,83 no cartão",
        "em até 12 vezes de R$ 95,83 no cartão",
        "R$ 1.149,90 em até 12x sem juros de R$ 95,83 no cartão",
        "em até <b>12 vezes</b> de <b>R$&nbsp;95,83</b> no cartão",
        "12x sem juros</p><p>R$ 95,83 no cartão",
    ],
)
def test_a_page_that_shows_only_an_instalment_is_unreadable(text: str) -> None:
    """AC1.12, on both saved pages."""
    assert "price" in problem(loaded(with_only_these_prices(text)))
    assert "price" in problem(loaded(changed(CARD_ONLY, CARD_ONLY_TEXT, text), CARD_ONLY_URL))


def test_an_instalment_after_sem_juros_does_not_spoil_a_good_page() -> None:
    line = "em até <b>12x de R$ 95,83</b> sem juros no cartão"

    assert seen(changed(RYZEN, line, "em até 12x sem juros de R$ 95,83 no cartão")) == seen(RYZEN)


def test_a_pix_price_after_a_total_in_instalments_is_kept() -> None:
    """AC1.13: the total does not say "no cartão", so only PIX is known."""
    listing = seen(with_only_these_prices("R$ 1.149,90 em até 12x sem juros</p><p>R$ 977,42 no PIX"))

    assert (listing.card_price, listing.pix_price) == (None, PIX)


def test_a_label_in_its_own_block_belongs_to_the_amount_before_it() -> None:
    """AC1.14 and D17: a known limit, to be checked in the first live run."""
    three_blocks = "R$ 1.149,90</p><p>À vista no PIX</p><p>R$ 977,42"
    listing = seen(with_only_these_prices(three_blocks))
    with_1x = seen(with_only_these_prices(f"{three_blocks}</p><p>1x de R$ 1.149,90 no cartão"))

    assert (listing.card_price, listing.pix_price) == (None, CARD)
    assert (with_1x.card_price, with_1x.pix_price) == (CARD, CARD)


def test_a_label_with_a_colon_before_the_amount_gives_no_price() -> None:
    assert "price" in problem(loaded(with_only_these_prices("R$ 1.399,90</p><p>No PIX: R$ 977,42")))


@pytest.mark.parametrize("label", ["No PIX à vista:", "À vista no PIX:", "No cartão de crédito:", "À vista:"])
@pytest.mark.parametrize(
    "place", ["{label} R$ 977,42", "<b>{label}</b> <b>R$&nbsp;977,42</b>", "{label}</p><p>R$ 977,42"]
)
def test_a_longer_label_with_a_colon_never_gives_the_old_price(label: str, place: str) -> None:
    """REV-1: 1.399,90 is an old price that is not struck out."""
    text = f"R$ 1.399,90</p><p>{place.format(label=label)}"

    assert "price" in problem(loaded(with_only_these_prices(text)))
    assert seen(showing(RYZEN, text)) == seen(RYZEN)


def test_the_shipping_price_in_the_next_paragraph_does_not_hide_the_price() -> None:
    listing = seen(with_only_these_prices("R$ 977,42 no PIX</p><p>R$ 1.149,90 no cartão</p><p>Frete: R$ 20,00"))

    assert (listing.card_price, listing.pix_price) == (CARD, PIX)


def test_an_a_vista_price_without_a_payment_method_is_unreadable() -> None:
    assert "à vista" in problem(loaded(changed(RYZEN, PIX_TEXT, "à vista")))


@pytest.mark.parametrize(
    "text",
    [
        "R$ 977,43 no PIX",
        "R$ 1.149,91 no cartão",
        "1x de R$ 1.099,90</p><p>1x de R$ 1.100,00",
        "1x de R$ 1.149,91",
        "1x de R$ 977,41",
    ],
    ids=["two PIX prices", "two card prices", "two 1x prices", "1x above regular", "1x below PIX"],
)
def test_contradictory_prices_are_unreadable(text: str) -> None:
    assert "price" in problem(loaded(showing(RYZEN, text)))


def test_a_pix_price_above_the_card_price_is_unreadable() -> None:
    assert "PIX" in problem(loaded(changed(RYZEN, "<p>R$ 977,42</p>", "<p>R$ 1.149,91</p>")))
    assert seen(changed(RYZEN, "<p>R$ 977,42</p>", "<p>R$ 1.149,90</p>")).pix_price == CARD


@pytest.mark.parametrize("price", [1, 5000, "977.42", None, MISSING])
def test_the_price_in_the_json_ld_is_never_used(price: object) -> None:
    assert seen(with_field(("offers", "price"), price)) == seen(RYZEN)


def test_missing_codes_do_not_fail_the_read() -> None:
    listing = seen(without_codes())

    assert listing.identifiers == ListingIdentifiers()
    assert (listing.card_price, listing.pix_price) == (CARD, PIX)


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("EAN: 0730143314442", ListingIdentifiers(gtin="0730143314442")),
        ("GTIN</p><p>0730143314442", ListingIdentifiers(gtin="0730143314442")),
        ("<b>Part Number:</b> 100-1", ListingIdentifiers(mpn="100-1")),
        ("MPN: 100-1", ListingIdentifiers(mpn="100-1")),
        ("Modelo: Ryzen 5", ListingIdentifiers(model="Ryzen 5")),
        ("Código: 21621", ListingIdentifiers()),
        ("Part Number: 21621", ListingIdentifiers()),
    ],
)
def test_codes_fall_back_to_their_labels(label: str, expected: ListingIdentifiers) -> None:
    assert seen(without_codes(label)).identifiers == expected


def test_a_code_given_as_a_number_falls_back_to_its_label() -> None:
    html = showing(with_field(("gtin13",), 730143314442), "EAN: 0730143314442")

    assert seen(with_field(("gtin13",), 730143314442)).identifiers.gtin is None
    assert seen(html).identifiers.gtin == "0730143314442"


def test_the_gtin_field_is_used_when_there_is_no_gtin13() -> None:
    assert seen(changed(RYZEN, '"gtin13"', '"gtin"')).identifiers.gtin == "0730143314442"


def test_terabytes_own_number_is_not_the_mpn() -> None:
    html = with_field(("mpn",), "21621")

    assert seen(html).identifiers.mpn is None
    assert seen(showing(html, "Part Number: 100-100001015BOX")).identifiers.mpn == "100-100001015BOX"


@pytest.mark.parametrize("sku", ["100-100001015BOX", "99999", MISSING])
def test_the_sku_is_neither_stored_nor_compared(sku: object) -> None:
    assert seen(with_field(("sku",), sku)) == seen(RYZEN)


def test_the_address_loses_its_query_string_and_fragment() -> None:
    listing = seen(RYZEN, f"{RYZEN_URL}?origem=busca#avaliacoes")

    assert (listing.url, listing.seen_at) == (RYZEN_URL, LOADED_AT)


# R2: identity


def test_a_new_slug_is_the_same_listing() -> None:
    new_url = f"{SITE}/produto/21621/novo-nome"

    assert seen(RYZEN, final_url=new_url) == replace(seen(RYZEN), url=new_url)


def test_another_number_is_unreadable() -> None:
    problem(loaded(RYZEN, final_url=f"{SITE}/produto/21622/processador-amd-ryzen-5-7600"))


# R3: limit per customer


@pytest.mark.parametrize(
    ("text", "limit"),
    [
        ("limite de 2 por CPF", 2),
        ("Limite de <strong>2</strong>&nbsp;unidades por cliente", 2),
        ("limite de 5 por CPF</p><p>limite de 2 por cliente", 2),
        ("limite de 2 por CPF</p><p>limite de 5 por cliente", 2),
        ('<a href="/produto/1/outro">limite de 2 por CPF</a>', None),
        ('<a href="/produto/21621/regras">limite de 2 por CPF</a>', 2),
        ("restam 2 unidades", None),
    ],
)
def test_the_limit_per_customer(text: str, limit: int | None) -> None:
    listing = seen(showing(RYZEN, text))

    assert (listing.per_customer_limit, listing.stock) == (limit, None)


# R4: out of stock


def test_the_saved_unavailable_page() -> None:
    listing = seen(UNAVAILABLE, UNAVAILABLE_URL)

    assert (listing.external_id, listing.stock) == ("21800", 0)
    assert (listing.card_price, listing.pix_price) == (None, None)


OUT_OF_STOCK_SIGNS = {
    "OutOfStock": with_field(("offers", "availability"), "https://schema.org/OutOfStock"),
    "SoldOut": with_field(("offers", "availability"), "SoldOut"),
    "esgotado": showing(RYZEN, "Esgotado"),
    "indisponível": showing(RYZEN, "INDISPONÍVEL"),
    "produto esgotado": showing(RYZEN, "Produto <b>esgotado</b>"),
    "produto indisponível": showing(RYZEN, "Produto indisponível"),
    "text with no availability": showing(with_field(("offers", "availability"), MISSING), "Esgotado"),
}


@pytest.mark.parametrize("html", OUT_OF_STOCK_SIGNS.values(), ids=OUT_OF_STOCK_SIGNS.keys())
def test_each_sign_of_being_out_of_stock_is_enough(html: str) -> None:
    assert (seen(html).stock, seen(html).card_price, seen(html).pix_price) == (0, CARD, PIX)

    priceless = seen(without_prices(html))
    assert (priceless.stock, priceless.card_price, priceless.pix_price) == (0, None, None)


@pytest.mark.parametrize(
    "text",
    ["Avise-me", "Restam 3 unidades", "O modelo anterior está esgotado", '<a href="/produto/1/x">Esgotado</a>'],
)
def test_other_texts_are_not_a_sign_of_being_out_of_stock(text: str) -> None:
    assert seen(showing(RYZEN, text)).stock is None


@pytest.mark.parametrize("availability", ["https://schema.org/LimitedAvailability", "http://schema.org/InStock"])
def test_an_available_product_has_an_unknown_stock(availability: str) -> None:
    assert seen(with_field(("offers", "availability"), availability)) == seen(RYZEN)


@pytest.mark.parametrize(
    "availability", [MISSING, None, "", "https://schema.org/PreOrder", "MARKER", True, ["https://schema.org/InStock"]]
)
def test_a_missing_or_unknown_availability_is_unreadable(availability: object) -> None:
    detail = problem(loaded(with_field(("offers", "availability"), availability)))

    assert "availability" in detail
    assert "MARKER" not in detail


# R5: condition and seller


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (showing(RYZEN, "Open Box"), Condition.USED),
        (showing(RYZEN, "Produto usado"), Condition.USED),
        (showing(RYZEN, "Seminovo"), Condition.USED),
        (showing(RYZEN, "Recondicionado"), Condition.REFURBISHED),
        (with_field(("name",), "Ryzen 5 7600 (Recondicionado)"), Condition.REFURBISHED),
        (with_field(("name",), "Ryzen 5 7600 Open Box"), Condition.USED),
        (changed(RYZEN, "NewCondition", "RefurbishedCondition"), Condition.REFURBISHED),
        (changed(RYZEN, "NewCondition", "UsedCondition"), Condition.USED),
        (with_field(("offers", "itemCondition"), MISSING), Condition.NEW),
        (showing(with_field(("offers", "itemCondition"), MISSING), "Usado"), Condition.USED),
        (showing(RYZEN, '<a href="/produto/1/x">Open Box</a>'), Condition.NEW),
    ],
)
def test_the_condition(html: str, expected: Condition) -> None:
    assert seen(html).condition is expected


@pytest.mark.parametrize(
    "text",
    [
        "Vendido por Outra Loja",
        "Vendido por: <b>Outra Loja</b>",
        "VENDIDO E ENTREGUE POR OUTRA LOJA",
        "Vendido por</p><p>Outra Loja",
        "Vendido por Outra Loja e entregue por Terabyte",
        "Entregue por Terabyte e vendido por Outra Loja",
        "Vendido por Terabytes Outra Loja",
        "Vendido por",
        f"Vendido por Outra Loja {HALF_EMOJI}",
    ],
)
def test_a_text_that_names_another_seller_is_unreadable(text: str) -> None:
    assert "Outra" not in problem(loaded(changed(RYZEN, SOLD_BY, text)))
    problem(loaded(showing(RYZEN, text)))  # also beside the text that names Terabyte


SPELLINGS = ["Terabyte", "TerabyteShop", "Terabyte Shop", "TERABYTESHOP"]


@pytest.mark.parametrize("text", ["", "Vendido por</p><p>Terabyte", *(f"Vendido por: {name}" for name in SPELLINGS)])
def test_terabyte_or_no_seller_text_is_accepted(text: str) -> None:
    assert seen(changed(RYZEN, SOLD_BY, text)) == seen(RYZEN)


@pytest.mark.parametrize(
    "seller", [MISSING, None, {}, {"name": None}, "Terabyte", *({"name": name} for name in SPELLINGS)], ids=repr
)
def test_terabyte_or_no_declared_seller_is_accepted(seller: object) -> None:
    assert seen(with_field(("offers", "seller"), seller)) == seen(RYZEN)


@pytest.mark.parametrize(
    "seller",
    [
        {"name": "Outra Loja"},
        {"name": "Loja Terabyte Parceira"},
        {"name": f"Outra Loja {HALF_EMOJI}"},
        {"name": 7},
        {"name": ""},
        "Outra Loja",
        [{"name": "Outra Loja"}],
    ],
    ids=repr,
)
def test_a_declared_seller_that_is_not_terabyte_is_unreadable(seller: object) -> None:
    detail = problem(loaded(with_field(("offers", "seller"), seller, changed(RYZEN, SOLD_BY, ""))))

    assert "seller" in detail
    assert "Outra" not in detail


# R7: gone pages and redirects


@pytest.mark.parametrize("status", [404, 410])
def test_a_missing_page_is_gone(status: int) -> None:
    assert parse_product_page(loaded("<p>nada</p>", status=status)) == Ok(ListingGone())


def test_the_not_found_page_is_gone() -> None:
    assert parse_product_page(loaded(NOT_FOUND)) == Ok(ListingGone())
    assert parse_product_page(loaded(NOT_FOUND, final_url=f"{SITE}/produto/21621/outro")) == Ok(ListingGone())


def test_a_general_not_found_page_is_unreadable() -> None:
    problem(loaded(changed(NOT_FOUND, "Produto não encontrado", "Página não encontrada")))


def test_a_page_with_a_product_is_not_gone() -> None:
    assert seen(showing(RYZEN, "Produto não encontrado")) == seen(RYZEN)


@pytest.mark.parametrize("path", ["/", "/hardware", "/hardware/processadores", "/produto/1/outro"])
def test_a_redirect_elsewhere_is_unreadable(path: str) -> None:
    for html in (RYZEN, NOT_FOUND):
        problem(loaded(html, final_url=SITE + path))


def test_a_redirect_to_another_site_is_unreadable() -> None:
    problem(loaded(RYZEN, final_url="https://www.example.com/produto/21621/processador-amd-ryzen-5-7600"))


# R8: damaged pages


@pytest.mark.parametrize("name", [MISSING, None, " ", True, 1.5, ["MARKER"], {"a": "MARKER"}, f"MARKER {HALF_EMOJI}"])
def test_a_product_needs_its_name(name: object) -> None:
    detail = problem(loaded(with_field(("name",), name)))

    assert "name" in detail
    assert "MARKER" not in detail


@pytest.mark.parametrize(
    "json_ld",
    [
        "",
        f"{JSON_LD_START}{{MARKER</script>",
        f'{JSON_LD_START}[1, null, {{"@type": "MARKER"}}]</script>',
        f"{JSON_LD_START}{'[' * 100_000}</script>",
    ],
    ids=["none", "damaged", "no product", "deeply nested"],
)
def test_a_page_without_its_json_ld_is_unreadable(json_ld: str) -> None:
    detail = problem(loaded(changed(RYZEN, JSON_LD, json_ld)))

    assert "JSON-LD" in detail
    assert "MARKER" not in detail


@pytest.mark.parametrize("html", ["", "MARKER", "<html><body><h1>Confirme que MARKER é humano</h1></body></html>"])
def test_another_page_at_the_address_is_unreadable(html: str) -> None:
    assert "MARKER" not in problem(loaded(html))


def fields(data: object, path: Path = ()) -> list[Path]:
    if not isinstance(data, dict):
        return [path]
    below = [field for key, value in data.items() for field in fields(value, (*path, key))]
    return [*([path] if path else []), *below]


FIELDS = fields(structured(RYZEN)[0])
DAMAGED_VALUES = (
    *(MISSING, None, True, 7, 1.5, -1, "", "MARKER"),
    *(f"MARKER {HALF_EMOJI}", ["MARKER"], {"a": "MARKER"}),
)


def assert_stored_or_a_clean_failure(html: str) -> None:
    result = parse_product_page(loaded(html))

    if isinstance(result, Err):
        assert result.error.kind is FailureKind.UNREADABLE
        assert result.error.detail.startswith(f"{RYZEN_URL}: ")
        assert "MARKER" not in result.error.detail
        return
    listing = result.value
    assert isinstance(listing, ObservedListing)
    codes = listing.identifiers
    for text in (listing.url, listing.title, codes.gtin, codes.brand, codes.model, codes.mpn):
        if text is not None:
            text.encode()  # raises on half of an emoji, as SQLite does


@pytest.mark.parametrize("path", FIELDS, ids=".".join)
def test_no_damaged_field_raises_or_reaches_the_failure(path: Path) -> None:
    for value in DAMAGED_VALUES:
        assert_stored_or_a_clean_failure(with_field(path, value))


@pytest.mark.parametrize(
    "text", re.findall(r"(?<=>)[^<>\n]*\w[^<>\n]*(?=<)", RYZEN[RYZEN.index("<main>") : RYZEN.index("</main>")])
)
def test_half_an_emoji_in_a_visible_text_never_raises(text: str) -> None:
    for damaged in (HALF_EMOJI + text, text + HALF_EMOJI, f"MARKER {HALF_EMOJI}"):
        assert_stored_or_a_clean_failure(RYZEN.replace(f">{text}<", f">{damaged}<"))


@pytest.mark.parametrize("label", ["EAN", "Part Number", "MPN", "Modelo"])
def test_half_an_emoji_in_a_label_is_a_missing_code(label: str) -> None:
    assert_stored_or_a_clean_failure(without_codes(f"{label}: 12345678{HALF_EMOJI}"))


def test_a_page_cut_anywhere_never_raises() -> None:
    for length in range(0, len(RYZEN), 40):
        assert_stored_or_a_clean_failure(RYZEN[:length])


@pytest.mark.parametrize("address", [RYZEN_URL + HALF_EMOJI, "https://[broken/produto/21621/x"])
def test_a_damaged_address_is_unreadable(address: str) -> None:
    problem(loaded(RYZEN, final_url=address))
