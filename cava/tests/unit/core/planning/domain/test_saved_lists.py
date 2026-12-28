from datetime import datetime, timedelta

from cava.core.planning.domain.saved_lists import saved_lists_of
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import PlanningMode
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)


def a_list(name: str, mode: PlanningMode = PlanningMode.PURCHASE, age_hours: int = 0) -> ShoppingList:
    created = ShoppingList.create(
        ShoppingListId.new(),
        name,
        mode,
        [LineDraft("Ryzen", 1, ("ryzen",), False, ())],
        NOW - timedelta(hours=age_hours),
    )
    assert isinstance(created, Ok)
    return created.value


def test_only_purchase_lists_are_saved_lists() -> None:
    purchase, quote = a_list("Upgrade"), a_list("Store request", PlanningMode.QUOTE)

    assert saved_lists_of([quote, purchase]) == (purchase,)


def test_of_each_name_only_the_newest_is_kept_in_the_order_given() -> None:
    newest, older, other = a_list("Upgrade"), a_list("Upgrade", age_hours=5), a_list("Office", age_hours=1)

    assert saved_lists_of([newest, other, older]) == (newest, other)


def test_names_are_compared_trimmed_and_ignoring_letter_case() -> None:
    newest, older = a_list("  Upgrade PC "), a_list("upgrade pc", age_hours=2)

    assert saved_lists_of([newest, older]) == (newest,)


def test_a_newer_quote_list_does_not_hide_an_older_purchase_list_of_the_same_name() -> None:
    quote, purchase = a_list("Upgrade", PlanningMode.QUOTE), a_list("Upgrade", age_hours=3)

    assert saved_lists_of([quote, purchase]) == (purchase,)


def test_no_lists_is_no_saved_lists() -> None:
    assert saved_lists_of(()) == ()
