from datetime import datetime
from decimal import Decimal

import pytest

from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.infrastructure.connectors.embedded_data import parse_json
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_offer import (
    ClosedOffer,
    Offer,
    amounts_shown_as_pix,
    listing_of,
    read_offer,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.mercado_livre_pages import offer

NOTHING: frozenset[Money] = frozenset()
HALF_EMOJI = "\ud83d"


def read(data: object, shown_as_pix: frozenset[Money] = NOTHING) -> Offer:
    result = read_offer(data, shown_as_pix, undeclared_status="active")
    assert isinstance(result, Ok), result
    assert isinstance(result.value, Offer)
    return result.value


def problem(data: object, shown_as_pix: frozenset[Money] = NOTHING, status: str | None = "active") -> str:
    result = read_offer(data, shown_as_pix, undeclared_status=status)
    assert isinstance(result, Err), result
    return result.error


def test_a_whole_offer() -> None:
    found = read(offer(7, 1020, pix=969, quantity=3))

    assert found.item_id == "MLB7"
    assert found.seller == Seller("7", "Loja 7", "5_green")
    assert (found.prices.card, found.prices.pix) == (Money.of("1020.00"), Money.of("969.00"))
    assert (found.declared_condition, found.stock) == (Condition.NEW, 3)


@pytest.mark.parametrize("item_id", [None, 7, "", "7", "MLA7", "MLB", "MLB7x", "MLB-7", HALF_EMOJI, ["MLB7"]])
def test_an_offer_needs_its_item_id(item_id: object) -> None:
    assert "item_id" in problem(offer(1, item_id=item_id))


@pytest.mark.parametrize("data", [None, [], "MLB1", 7, {}])
def test_what_is_not_an_offer_is_unreadable(data: object) -> None:
    assert "item_id" in problem(data)


# D6: condition


@pytest.mark.parametrize(
    ("declared", "condition"),
    [
        ("new", Condition.NEW),
        ("used", Condition.USED),
        ("refurbished", Condition.REFURBISHED),
        (None, Condition.UNKNOWN),
        ("", Condition.UNKNOWN),
        (" ", Condition.UNKNOWN),
        (1, Condition.UNKNOWN),
        (True, Condition.UNKNOWN),
        ("novo", Condition.UNKNOWN),
        ("not_specified", Condition.UNKNOWN),
        (["new"], Condition.UNKNOWN),
        ({}, Condition.UNKNOWN),
    ],
)
def test_only_the_known_conditions_are_taken(declared: object, condition: Condition) -> None:
    assert read(offer(1) | {"condition": declared}).declared_condition is condition


def test_a_missing_condition_is_unknown() -> None:
    assert read(offer(1, condition=None)).declared_condition is Condition.UNKNOWN


@pytest.mark.parametrize(
    ("title", "condition"),
    [
        ("Ryzen 5 7600", Condition.NEW),
        ("Ryzen 5 7600 Open Box", Condition.USED),
        ("Ryzen 5 7600 (usado)", Condition.USED),
        ("Ryzen 5 7600 Recondicionado", Condition.REFURBISHED),
    ],
)
def test_a_mark_in_the_title_wins(title: str, condition: Condition) -> None:
    now = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
    url = "https://www.mercadolivre.com.br/p/MLB1"

    result = listing_of(read(offer(1)), title=title, url=url, seen_at=now, identifiers=ListingIdentifiers())

    assert isinstance(result, Ok)
    assert result.value.condition is condition


def test_a_listing_that_the_domain_refuses_is_an_error_without_its_text() -> None:
    now = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)

    result = listing_of(read(offer(1)), title="x", url="MARKER", seen_at=now, identifiers=ListingIdentifiers())

    assert isinstance(result, Err)
    assert "MARKER" not in result.error


# D3: seller


@pytest.mark.parametrize("seller_id", [None, "", " ", True, Decimal("1.5"), [], {}, HALF_EMOJI])
def test_a_seller_without_a_readable_id_makes_the_offer_unreadable(seller_id: object) -> None:
    data = offer(1)
    data["seller"]["id"] = seller_id

    assert "seller.id" in problem(data)


@pytest.mark.parametrize("name", [None, "", " ", 5, [], f"ABC{HALF_EMOJI}"])
def test_a_seller_without_a_readable_name_makes_the_offer_unreadable(name: object) -> None:
    data = offer(1)
    data["seller"]["nickname"] = name

    assert "seller.nickname" in problem(data)


@pytest.mark.parametrize("seller", [None, "ABC", 7, []])
def test_a_damaged_seller_makes_the_offer_unreadable(seller: object) -> None:
    assert "seller" in problem(offer(1) | {"seller": seller})


@pytest.mark.parametrize(
    ("reputation", "shown"),
    [
        ({"power_seller_status": "platinum", "level_id": "5_green"}, "platinum"),
        ({"power_seller_status": None, "level_id": "5_green"}, "5_green"),
        ({"power_seller_status": HALF_EMOJI, "level_id": 5}, None),
        ({}, None),
        (None, None),
        ("platinum", None),
    ],
)
def test_the_reputation_is_optional(reputation: object, shown: str | None) -> None:
    data = offer(1)
    data["seller"]["reputation"] = reputation

    assert read(data).seller == Seller("1", "Loja 1", shown)


def test_a_seller_id_may_be_text() -> None:
    data = offer(1)
    data["seller"]["id"] = "1"

    assert read(data).seller == read(offer(1)).seller


# D12: prices


def test_pix_is_never_computed() -> None:
    assert read(offer(1, 1020)).prices.pix is None


@pytest.mark.parametrize("pix", [None, 0, -5, "969", True, [], 10**9])
def test_a_pix_price_that_is_no_price_is_missing(pix: object) -> None:
    assert read(offer(1) | {"price": {"amount": 1020, "currency_id": "BRL", "pix_amount": pix}}).prices.pix is None


@pytest.mark.parametrize("amount", [None, 0, -1, "1020", True, [], {}, 10**9, Decimal("0.001")])
def test_an_available_offer_needs_a_price(amount: object) -> None:
    assert "price.amount" in problem(offer(1) | {"price": {"amount": amount, "currency_id": "BRL"}})


@pytest.mark.parametrize("price", [None, 1020, [], {}])
def test_an_available_offer_needs_a_price_object(price: object) -> None:
    assert "price" in problem(offer(1) | {"price": price})


def test_an_offer_out_of_stock_needs_no_price() -> None:
    found = read(offer(1, quantity=0) | {"price": None})

    assert (found.prices.card, found.prices.pix, found.stock) == (None, None, 0)


def test_pix_above_card_is_unreadable_and_equal_is_not() -> None:
    assert "pix_amount" in problem(offer(1, 1000, pix=1001))
    assert read(offer(1, 1000, pix=1000)).prices.pix == Money.of("1000.00")


@pytest.mark.parametrize("currency", ["USD", "brl", "", None, 1, ["BRL"], HALF_EMOJI])
def test_another_currency_is_unreadable(currency: object) -> None:
    assert "currency_id" in problem(offer(1) | {"price": {"amount": 1020, "currency_id": currency}})


def test_prices_are_exact() -> None:
    # As a float, 1020.005 is a little less than it says, and would round down.
    data = parse_json(
        '{"item_id": "MLB1", "seller": {"id": 1, "nickname": "A"}, '
        '"price": {"amount": 1020.005, "pix_amount": 0.29, "currency_id": "BRL"}}'
    )

    found = read(data)

    assert (found.prices.card, found.prices.pix) == (Money.of("1020.01"), Money.of("0.29"))


def test_an_amount_shown_as_pix_needs_its_pix_price() -> None:
    shown = frozenset({Money.of("1020.00")})

    assert "no Pix" in problem(offer(1, 1020), shown)
    assert read(offer(1, 1074, pix=1020), shown).prices.pix == Money.of("1020.00")
    assert read(offer(1, 1035), shown).prices.card == Money.of("1035.00")
    # The amount is another seller's PIX price: this offer has its own.
    assert read(offer(1, 1020, pix=969), shown).prices.card == Money.of("1020.00")


@pytest.mark.parametrize(
    "blocks",
    [
        ("R$ 1.020,00 no Pix",),
        ("R$ 1.020 no pix",),
        ("R$ 1.020,00", "no Pix"),
        ("R$ 1.020,00 à vista no Pix",),
        ("R$ 1.020,00", "5% OFF no Pix"),
        ("R$ 1.020,00 com 5% de desconto no Pix",),
        ("R$ 1.020,00 via Pix",),
        ("R$ 1.020,00 (no Pix)",),
    ],
)
def test_amounts_called_no_pix(blocks: tuple[str, ...]) -> None:
    assert amounts_shown_as_pix(blocks) == {Money.of("1020.00")}


@pytest.mark.parametrize(
    "blocks",
    [
        (),
        ("R$ 1.020,00",),
        ("R$ 1.020,00", "em até 10x de R$ 102,00 sem juros"),
        ("R$ 1.020,00 no cartão ou no Pix",),
        ("R$ 1.020,00", "No Pix: R$ 969,00"),
        ("R$ 1.020,00 no Pixel",),
    ],
)
def test_other_amounts_are_not_pix(blocks: tuple[str, ...]) -> None:
    assert amounts_shown_as_pix(blocks) == frozenset()


# D13: stock and status


@pytest.mark.parametrize(("quantity", "stock"), [(3, 3), (1, 1), (0, 0), (None, None)])
def test_the_quantity_is_the_stock(quantity: int | None, stock: int | None) -> None:
    assert read(offer(1) | {"available_quantity": quantity}).stock == stock


@pytest.mark.parametrize("quantity", [-1, Decimal("1.5"), Decimal("3.0"), "3", "", True, [], {}, 10**9, 10**30])
def test_a_quantity_that_is_no_quantity_is_unreadable(quantity: object) -> None:
    assert "available_quantity" in problem(offer(1) | {"available_quantity": quantity})


def test_paused_is_out_of_stock() -> None:
    assert read(offer(1, quantity=5, status="paused")).stock == 0


def test_closed_needs_nothing_but_the_item() -> None:
    data = {"item_id": "MLB1", "status": "closed"}

    assert read_offer(data, NOTHING, undeclared_status=None) == Ok(ClosedOffer(read(offer(1)).item_id))


@pytest.mark.parametrize("status", ["", "under_review", "Active", 1, True, [], HALF_EMOJI])
def test_another_status_is_unreadable(status: object) -> None:
    assert "status" in problem(offer(1, status=status))


def test_a_missing_status_is_what_the_page_says_it_is() -> None:
    assert "status" in problem(offer(1), status=None)
    assert read(offer(1)).stock == 5
