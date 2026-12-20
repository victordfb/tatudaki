from datetime import datetime

import pytest

from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.shopping_list import (
    Line,
    LineDraft,
    ShoppingList,
    ShoppingListId,
    ShoppingListRejected,
)
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

CREATED_AT = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)


def a_draft(
    label: str = "Ryzen 5 7600",
    quantity: int = 1,
    accepted_products: tuple[str, ...] = ("ryzen-5-7600",),
    used_allowed: bool = False,
    refs: tuple[str, ...] = (),
) -> LineDraft:
    return LineDraft(label, quantity, accepted_products, used_allowed, refs)


def create(name: str, *drafts: LineDraft) -> ShoppingList | ShoppingListRejected:
    match ShoppingList.create(ShoppingListId.new(), name, PlanningMode.PURCHASE, drafts, CREATED_AT):
        case Ok(shopping_list):
            return shopping_list
        case Err(rejected):
            return rejected


def an_offer(product: str, condition: Condition = Condition.NEW) -> Offer:
    return Offer(
        offer_id=OfferId(f"kabum-{product}"),
        product_id=ProductId(product),
        order_group=OrderGroup("Kabum"),
        condition=condition,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of("100.00")}),
        stock=None,
        per_customer_limit=None,
        seen_at=CREATED_AT,
        expected_arrival=None,
    )


def a_line(*, used_allowed: bool = False) -> Line:
    return Line(
        1, "Ryzen 5 7600", Quantity(1), (ProductId("ryzen-5-7600"), ProductId("ryzen-5-7600x")), used_allowed, ()
    )


def test_valid_list_numbers_its_lines_in_draft_order() -> None:
    shopping_list = create(
        "Ryzen split",
        a_draft("Ryzen 5 7600", 3, ("ryzen-5-7600", "ryzen-5-7600x"), refs=("ref-1",)),
        a_draft("SSD 1TB", 1, ("ssd-1tb",), used_allowed=True),
    )

    assert isinstance(shopping_list, ShoppingList)
    assert shopping_list.name == "Ryzen split"
    assert shopping_list.mode is PlanningMode.PURCHASE
    assert shopping_list.created_at == CREATED_AT
    assert shopping_list.lines == (
        Line(
            1, "Ryzen 5 7600", Quantity(3), (ProductId("ryzen-5-7600"), ProductId("ryzen-5-7600x")), False, ("ref-1",)
        ),
        Line(2, "SSD 1TB", Quantity(1), (ProductId("ssd-1tb"),), True, ()),
    )
    assert shopping_list.product_ids() == {ProductId("ryzen-5-7600"), ProductId("ryzen-5-7600x"), ProductId("ssd-1tb")}
    assert shopping_list.line(2).label == "SSD 1TB"


def test_line_lookup_of_an_absent_number_raises_key_error() -> None:
    shopping_list = create("Ryzen split", a_draft())
    assert isinstance(shopping_list, ShoppingList)

    with pytest.raises(KeyError):
        shopping_list.line(2)


@pytest.mark.parametrize(
    ("name", "drafts", "expected_problem"),
    [
        (" ", (a_draft(),), "the shopping list name is blank"),
        ("Ryzen split", (), "the shopping list has no lines"),
        ("Ryzen split", (a_draft(label="  "),), "line 1: the label is blank"),
        ("Ryzen split", (a_draft(quantity=0),), "line 1: quantity must be at least 1, got 0"),
        ("Ryzen split", (a_draft(accepted_products=()),), "line 1: no accepted products"),
        ("Ryzen split", (a_draft(accepted_products=("ssd-1tb", " ")),), "line 1: blank product id"),
        (
            "Ryzen split",
            (a_draft(accepted_products=("ssd-1tb", "ssd-1tb")),),
            "line 1: product ssd-1tb is listed twice",
        ),
    ],
)
def test_create_rejects_each_invalid_input_with_its_problem(
    name: str, drafts: tuple[LineDraft, ...], expected_problem: str
) -> None:
    assert create(name, *drafts) == ShoppingListRejected((expected_problem,))


def test_create_collects_every_problem_in_order() -> None:
    rejected = create(
        "",
        a_draft(),
        a_draft(label="", quantity=-2, accepted_products=("ssd-1tb", "", "ssd-1tb", "ssd-1tb")),
        a_draft(accepted_products=()),
    )

    assert rejected == ShoppingListRejected(
        (
            "the shopping list name is blank",
            "line 2: the label is blank",
            "line 2: quantity must be at least 1, got -2",
            "line 2: blank product id",
            "line 2: product ssd-1tb is listed twice",
            "line 3: no accepted products",
        )
    )
    assert isinstance(rejected, ShoppingListRejected)
    assert rejected.message.startswith("the shopping list name is blank; line 2: the label is blank; ")


def test_direct_construction_with_invalid_values_raises() -> None:
    with pytest.raises(ValueError, match="no lines"):
        ShoppingList(ShoppingListId.new(), "Ryzen split", PlanningMode.QUOTE, (), CREATED_AT)
    with pytest.raises(ValueError, match="listed twice"):
        Line(1, "SSD", Quantity(1), (ProductId("ssd-1tb"), ProductId("ssd-1tb")), False, ())
    with pytest.raises(ValueError, match="numbered"):
        ShoppingList(ShoppingListId.new(), "Ryzen split", PlanningMode.QUOTE, (a_line(),) * 2, CREATED_AT)


def test_shopping_list_ids_are_time_ordered_uuid7() -> None:
    first, second = ShoppingListId.new(), ShoppingListId.new()

    assert first.value.version == 7
    assert first.value < second.value


def test_line_rejects_an_offer_for_a_product_it_does_not_accept() -> None:
    assert not a_line().accepts(an_offer("ssd-1tb"))


def test_line_accepts_a_new_offer_for_any_accepted_product() -> None:
    assert a_line().accepts(an_offer("ryzen-5-7600x"))


@pytest.mark.parametrize(("used_allowed", "accepted"), [(False, False), (True, True)])
def test_line_accepts_a_used_offer_only_when_used_is_allowed(used_allowed: bool, accepted: bool) -> None:
    assert a_line(used_allowed=used_allowed).accepts(an_offer("ryzen-5-7600", Condition.USED)) is accepted
