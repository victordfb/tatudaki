from typing import Any

import pytest

from cava.core.planning.domain.values import Condition, OrderGroup, ProductId, Quantity


@pytest.mark.parametrize("blank", ["", "   "])
def test_product_id_cannot_be_blank(blank: str) -> None:
    with pytest.raises(ValueError, match="blank"):
        ProductId(blank)


def test_product_id_is_stored_as_given() -> None:
    assert ProductId(" ryzen-5-7600").value == " ryzen-5-7600"


@pytest.mark.parametrize("units", [0, -1])
def test_quantity_must_be_at_least_one(units: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        Quantity(units)


@pytest.mark.parametrize("units", [True, 1.0, "1"])
def test_quantity_accepts_only_ints(units: Any) -> None:
    with pytest.raises(TypeError):
        Quantity(units)


def test_order_group_without_seller_is_named_after_the_source() -> None:
    assert OrderGroup("Kabum").display_name == "Kabum"


def test_order_group_with_seller_names_the_marketplace_and_the_seller() -> None:
    assert OrderGroup("Mercado Livre", "XYZ").display_name == "Mercado Livre \u00b7 XYZ"


def test_order_group_sort_key_puts_the_source_itself_before_its_sellers() -> None:
    groups = [OrderGroup("Mercado Livre", "XYZ"), OrderGroup("Kabum"), OrderGroup("Mercado Livre")]

    assert sorted(groups, key=lambda group: group.sort_key) == [
        OrderGroup("Kabum"),
        OrderGroup("Mercado Livre"),
        OrderGroup("Mercado Livre", "XYZ"),
    ]


@pytest.mark.parametrize(("source", "seller"), [("", None), (" ", None), ("Mercado Livre", ""), ("Mercado Livre", " ")])
def test_order_group_rejects_blank_source_or_seller(source: str, seller: str | None) -> None:
    with pytest.raises(ValueError, match="blank"):
        OrderGroup(source, seller)


@pytest.mark.parametrize(
    ("condition", "counts_as_used"),
    [(Condition.NEW, False), (Condition.USED, True), (Condition.REFURBISHED, True), (Condition.UNKNOWN, True)],
)
def test_every_condition_but_new_counts_as_used(condition: Condition, counts_as_used: bool) -> None:
    assert condition.counts_as_used is counts_as_used
