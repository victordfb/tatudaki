from datetime import date, datetime

import pytest

from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.shopping_list import (
    DEFAULT_EXTRA_UNITS_CAP,
    Line,
    LineDraft,
    LineRejection,
    ShoppingList,
    ShoppingListId,
    ShoppingListRejected,
    UsefulExtra,
    UsefulExtraDraft,
    shopping_list_problems,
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


@pytest.mark.parametrize("condition", [Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN])
@pytest.mark.parametrize(("used_allowed", "accepted"), [(False, False), (True, True)])
def test_line_accepts_an_offer_that_counts_as_used_only_when_used_is_allowed(
    used_allowed: bool, accepted: bool, condition: Condition
) -> None:
    assert a_line(used_allowed=used_allowed).accepts(an_offer("ryzen-5-7600", condition)) is accepted


def test_a_line_that_allows_used_offers_still_accepts_new_ones() -> None:
    assert a_line(used_allowed=True).accepts(an_offer("ryzen-5-7600"))


def create_with_extras(
    *useful_extras: UsefulExtraDraft, lines: tuple[LineDraft, ...] = (a_draft(),)
) -> ShoppingList | ShoppingListRejected:
    match ShoppingList.create(
        ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, lines, CREATED_AT, useful_extras=useful_extras
    ):
        case Ok(shopping_list):
            return shopping_list
        case Err(rejected):
            return rejected


def a_capped_draft(cap: int) -> LineDraft:
    return LineDraft("Fan", 2, ("fan",), False, (), cap)


def test_a_line_allows_one_extra_unit_by_default() -> None:
    shopping_list = create("Upgrade", a_draft())

    assert isinstance(shopping_list, ShoppingList)
    assert DEFAULT_EXTRA_UNITS_CAP == 1
    assert shopping_list.lines[0].extra_units_cap == 1
    assert a_line().extra_units_cap == 1
    assert shopping_list.useful_extras == ()


@pytest.mark.parametrize("cap", [0, 5])
def test_a_line_keeps_the_cap_it_sets(cap: int) -> None:
    shopping_list = create("Upgrade", a_capped_draft(cap))

    assert isinstance(shopping_list, ShoppingList)
    assert shopping_list.lines[0].extra_units_cap == cap


def test_a_negative_extra_units_cap_is_rejected() -> None:
    assert create("Upgrade", a_draft(), a_capped_draft(-1)) == ShoppingListRejected(
        ("line 2: the extra units cap must be at least 0, got -1",)
    )
    with pytest.raises(ValueError, match="extra units cap must be at least 0, got -1"):
        Line(1, "Fan", Quantity(1), (ProductId("fan"),), False, (), -1)


def test_useful_extras_are_kept_in_order_and_their_products_are_fetched() -> None:
    shopping_list = create_with_extras(
        UsefulExtraDraft("Pasta térmica", ("pasta", "pasta-pro")), UsefulExtraDraft("Cabo", ("cabo",))
    )

    assert isinstance(shopping_list, ShoppingList)
    assert shopping_list.useful_extras == (
        UsefulExtra("Pasta térmica", (ProductId("pasta"), ProductId("pasta-pro"))),
        UsefulExtra("Cabo", (ProductId("cabo"),)),
    )
    assert shopping_list.product_ids() == {
        ProductId("ryzen-5-7600"),
        ProductId("pasta"),
        ProductId("pasta-pro"),
        ProductId("cabo"),
    }


@pytest.mark.parametrize(
    ("useful_extras", "expected_problem"),
    [
        ((UsefulExtraDraft(" ", ("pasta",)),), "useful extra 1: the label is blank"),
        ((UsefulExtraDraft("Pasta", ()),), "useful extra 1: no accepted products"),
        ((UsefulExtraDraft("Pasta", ("pasta", " ")),), "useful extra 1: blank product id"),
        ((UsefulExtraDraft("Pasta", ("pasta", "pasta")),), "useful extra 1: product pasta is listed twice"),
        (
            (UsefulExtraDraft("Pasta", ("pasta",)), UsefulExtraDraft("Outra", ("pasta",))),
            "useful extra 2: product pasta is already in useful extra 1",
        ),
    ],
)
def test_each_invalid_useful_extra_is_rejected_with_its_problem(
    useful_extras: tuple[UsefulExtraDraft, ...], expected_problem: str
) -> None:
    assert create_with_extras(*useful_extras) == ShoppingListRejected((expected_problem,))


def test_useful_extra_problems_come_after_every_line_problem() -> None:
    rejected = create_with_extras(
        UsefulExtraDraft("", ("pasta",)),
        UsefulExtraDraft("Outra", ("pasta",)),
        lines=(a_capped_draft(-1), a_draft(label="")),
    )

    assert rejected == ShoppingListRejected(
        (
            "line 1: the extra units cap must be at least 0, got -1",
            "line 2: the label is blank",
            "useful extra 1: the label is blank",
            "useful extra 2: product pasta is already in useful extra 1",
        )
    )


def test_a_useful_extra_sharing_a_product_with_a_line_is_not_an_error() -> None:
    assert isinstance(create_with_extras(UsefulExtraDraft("CPU", ("ryzen-5-7600",))), ShoppingList)


def test_a_useful_extra_accepts_only_new_offers_of_its_products() -> None:
    useful_extra = UsefulExtra("Pasta térmica", (ProductId("pasta"),))

    assert useful_extra.accepts(an_offer("pasta"))
    assert not useful_extra.accepts(an_offer("cabo"))
    for condition in (Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN):
        assert not useful_extra.accepts(an_offer("pasta", condition))


def test_direct_construction_of_invalid_useful_extras_raises() -> None:
    with pytest.raises(ValueError, match="blank label"):
        UsefulExtra(" ", (ProductId("pasta"),))
    with pytest.raises(ValueError, match="no accepted products"):
        UsefulExtra("Pasta", ())
    with pytest.raises(ValueError, match="listed twice"):
        UsefulExtra("Pasta", (ProductId("pasta"), ProductId("pasta")))
    pasta = UsefulExtra("Pasta", (ProductId("pasta"),))
    with pytest.raises(ValueError, match="two useful extras"):
        ShoppingList(ShoppingListId.new(), "Upgrade", PlanningMode.QUOTE, (a_line(),), CREATED_AT, (pasta, pasta))


@pytest.mark.parametrize("mode", list(PlanningMode))
@pytest.mark.parametrize(
    "deadline", [date(2027, 1, 15), date(2020, 1, 1), None], ids=["future", "already past", "no deadline"]
)
def test_a_list_of_either_mode_keeps_its_deadline(mode: PlanningMode, deadline: date | None) -> None:
    created = ShoppingList.create(ShoppingListId.new(), "Upgrade", mode, [a_draft()], CREATED_AT, deadline=deadline)

    assert isinstance(created, Ok)
    assert created.value.deadline == deadline


def test_a_list_has_no_deadline_by_default() -> None:
    shopping_list = create("Upgrade", a_draft())

    assert isinstance(shopping_list, ShoppingList)
    assert shopping_list.deadline is None


def test_the_deadline_cannot_be_a_datetime() -> None:
    with pytest.raises(TypeError, match="calendar date"):
        ShoppingList.create(
            ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, [a_draft()], CREATED_AT, deadline=CREATED_AT
        )


@pytest.mark.parametrize("rejection", LineRejection)
def test_a_rejected_draft_becomes_a_line_without_products(rejection: LineRejection) -> None:
    shopping_list = create("Upgrade", LineDraft("GPU", 2, (), False, ("ref",), rejection=rejection), a_draft())

    assert isinstance(shopping_list, ShoppingList)
    [rejected, accepted] = shopping_list.lines
    assert (rejected.rejection, rejected.accepted_products, rejected.refs) == (rejection, (), ("ref",))
    assert accepted.rejection is None
    assert shopping_list.product_ids() == {ProductId("ryzen-5-7600")}
    assert not rejected.accepts(an_offer("ryzen-5-7600"))


def test_a_line_has_either_products_or_a_rejection() -> None:
    with pytest.raises(ValueError, match="no accepted products"):
        Line(1, "GPU", Quantity(1), (), False, ())
    with pytest.raises(ValueError, match="a rejected line has no accepted products"):
        Line(1, "GPU", Quantity(1), (ProductId("gpu"),), False, (), rejection=LineRejection.AMBIGUOUS_MODEL)


def test_a_rejected_draft_is_still_checked_for_everything_else() -> None:
    draft = LineDraft(" ", 0, (), False, (), -1, rejection=LineRejection.IDENTIFIER_CONFLICT)

    assert create("Upgrade", draft) == ShoppingListRejected(
        (
            "line 1: the label is blank",
            "line 1: quantity must be at least 1, got 0",
            "line 1: the extra units cap must be at least 0, got -1",
        )
    )


def test_an_unresolved_line_needs_no_products_yet_and_may_not_have_them() -> None:
    unresolved, both, neither = a_draft(accepted_products=()), a_draft(), a_draft(accepted_products=())

    assert shopping_list_problems("Upgrade", [unresolved], unresolved_lines={1}) == ()
    [first, second] = shopping_list_problems("Upgrade", [unresolved, both, neither], unresolved_lines={1, 2})
    assert first.startswith("line 2: ")
    assert "together" in first
    assert second == "line 3: no accepted products"
