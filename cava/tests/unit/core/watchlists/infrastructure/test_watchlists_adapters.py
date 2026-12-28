"""The adapters that translate between watchlists and the other contexts, over a scripted mediator."""

from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid7

import pytest

from cava.core.alerts.application.commands.clear_alert import ClearAlert
from cava.core.alerts.application.commands.raise_alert import RaiseAlert
from cava.core.collection.application.queries.list_price_history import ListPriceHistory, PricePointView
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_best_offers import BestOfferView, ListBestOffers
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.ports.best_prices import BestPrice
from cava.core.watchlists.application.ports.coupon_sources import CouponUse
from cava.core.watchlists.application.ports.product_resolver import ResolvedProduct, UnresolvableProduct
from cava.core.watchlists.application.ports.saved_list_plans import PlanRecord, SavedListRef
from cava.core.watchlists.domain.coupon_lowering import CouponKey
from cava.core.watchlists.domain.price_rules import HistoryPoint
from cava.core.watchlists.infrastructure.alerts_gateway import AlertsGateway
from cava.core.watchlists.infrastructure.collection_price_history import CollectionPriceHistory
from cava.core.watchlists.infrastructure.discounts_verified_coupons import DiscountsVerifiedCoupons
from cava.core.watchlists.infrastructure.identified_product_resolver import IdentifiedProductResolver
from cava.core.watchlists.infrastructure.planning_applied_coupons import PlanningAppliedCoupons
from cava.core.watchlists.infrastructure.planning_best_prices import PlanningBestPrices
from cava.core.watchlists.infrastructure.planning_saved_list_plans import PlanningSavedListPlans
from tests.monitoring_world import sao_paulo

LIST_ID, OTHER_LIST = UUID(int=1), UUID(int=2)
PRODUCT = UUID(int=5070)


class Failure:
    message = "the context said no"


class ScriptedMediator:
    """Answers by the type of the request and keeps what it was asked."""

    def __init__(self, **answers: Any) -> None:
        self.answers = {name: answer for name, answer in answers.items()}
        self.sent: list[Any] = []

    def send(self, request: Any) -> Any:
        self.sent.append(request)
        return self.answers[type(request).__name__]


class TestAlertsGateway:
    def test_raise_returns_the_outcome_and_sends_the_payload_as_a_plain_dict(self) -> None:
        mediator = ScriptedMediator(RaiseAlert=Ok(SimpleNamespace(outcome="suppressed")))

        outcome = AlertsGateway(mediator).raise_alert("price_below_target", "s", "t", {"price": "1.00", "n": 2})

        assert outcome == "suppressed"
        assert mediator.sent == [RaiseAlert("price_below_target", "s", "t", {"price": "1.00", "n": 2})]

    def test_a_failed_raise_is_an_exception_with_the_reason(self) -> None:
        gateway = AlertsGateway(ScriptedMediator(RaiseAlert=Err(Failure())))

        with pytest.raises(RuntimeError, match="cannot raise the alert list_cheaper abc: the context said no"):
            gateway.raise_alert("list_cheaper", "abc", "t", {})

    def test_clear_returns_whether_an_open_alert_was_cleared(self) -> None:
        mediator = ScriptedMediator(ClearAlert=Ok(SimpleNamespace(cleared=True)))

        assert AlertsGateway(mediator).clear_alert("list_cheaper", "abc") is True
        assert mediator.sent == [ClearAlert("list_cheaper", "abc")]

    def test_a_failed_clear_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot clear the alert"):
            AlertsGateway(ScriptedMediator(ClearAlert=Err(Failure()))).clear_alert("a", "b")

    def test_the_open_subjects_ask_for_the_open_alerts_of_the_type(self) -> None:
        views = (SimpleNamespace(subject="one"), SimpleNamespace(subject="two"))
        mediator = ScriptedMediator(ListAlerts=Ok(views))

        subjects = AlertsGateway(mediator).open_subjects("price_90_day_low")

        assert subjects == ("one", "two")
        [request] = mediator.sent
        assert (request.open_only, request.alert_type) == (True, "price_90_day_low")
        assert request.limit >= 1000

    def test_a_failed_read_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot read the open price_below_target alerts"):
            AlertsGateway(ScriptedMediator(ListAlerts=Err(Failure()))).open_subjects("price_below_target")


class TestProductResolver:
    def line(self, **fields: Any) -> Any:
        defaults = {"product_ids": (PRODUCT,), "created_product_ids": (), "rejection": None, "detail": None}
        return SimpleNamespace(**{**defaults, **fields})

    def test_a_resolved_line_gives_the_product_and_whether_it_was_created(self) -> None:
        created = ScriptedMediator(
            ResolveProducts=Ok(SimpleNamespace(lines=(self.line(created_product_ids=(PRODUCT,)),)))
        )
        known = ScriptedMediator(ResolveProducts=Ok(SimpleNamespace(lines=(self.line(),))))

        assert IdentifiedProductResolver(created).resolve("7891234567895", None, None, None) == ResolvedProduct(
            PRODUCT, True
        )
        assert IdentifiedProductResolver(known).resolve("7891234567895", None, None, None) == ResolvedProduct(
            PRODUCT, False
        )

    def test_the_identifiers_are_sent_as_one_line_with_one_item(self) -> None:
        mediator = ScriptedMediator(ResolveProducts=Ok(SimpleNamespace(lines=(self.line(),))))

        IdentifiedProductResolver(mediator).resolve("7891234567895", "MPN", "AMD", "7600")

        [request] = mediator.sent
        [[item]] = request.lines
        assert (item.ean, item.mpn, item.brand, item.model) == ("7891234567895", "MPN", "AMD", "7600")

    def test_a_rejected_line_is_unresolvable_with_its_detail(self) -> None:
        mediator = ScriptedMediator(
            ResolveProducts=Ok(SimpleNamespace(lines=(self.line(rejection="ambiguous_model", detail="two matches"),)))
        )

        assert IdentifiedProductResolver(mediator).resolve(None, None, "AMD", "7600") == UnresolvableProduct(
            "ambiguous_model", "two matches"
        )

    def test_a_failed_command_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot resolve the product"):
            IdentifiedProductResolver(ScriptedMediator(ResolveProducts=Err(Failure()))).resolve("1", None, None, None)


class TestBestPrices:
    def test_the_views_become_best_prices_by_product(self) -> None:
        view = BestOfferView(str(PRODUCT), Money.of("3450.00"), "pix", "Kabum", None, sao_paulo(28, 10))
        mediator = ScriptedMediator(ListBestOffers=Ok((view,)))

        prices = PlanningBestPrices(mediator).best_for(frozenset({PRODUCT}), sao_paulo(28, 11))

        assert prices == {PRODUCT: BestPrice(Money.of("3450.00"), "Kabum", sao_paulo(28, 10))}
        assert mediator.sent == [ListBestOffers(frozenset({str(PRODUCT)}), sao_paulo(28, 11))]

    def test_a_failed_query_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot read the best offers"):
            PlanningBestPrices(ScriptedMediator(ListBestOffers=Err(Failure()))).best_for(frozenset(), sao_paulo(28, 11))


class TestPriceHistory:
    def test_the_points_are_grouped_by_product_in_the_order_given(self) -> None:
        other = UUID(int=7)
        views = (
            PricePointView(str(PRODUCT), "kabum", sao_paulo(10, 8), Money.of("3600.00")),
            PricePointView(str(other), "kabum", sao_paulo(10, 9), Money.of("1.00")),
            PricePointView(str(PRODUCT), "pichau", sao_paulo(11, 8), Money.of("3500.00")),
        )
        mediator = ScriptedMediator(ListPriceHistory=Ok(views))

        history = CollectionPriceHistory(mediator).points(
            frozenset({PRODUCT, other}), sao_paulo(1, 8), sao_paulo(28, 8)
        )

        assert history == {
            PRODUCT: (
                HistoryPoint(sao_paulo(10, 8), Money.of("3600.00")),
                HistoryPoint(sao_paulo(11, 8), Money.of("3500.00")),
            ),
            other: (HistoryPoint(sao_paulo(10, 9), Money.of("1.00")),),
        }
        assert mediator.sent == [
            ListPriceHistory(frozenset({str(PRODUCT), str(other)}), sao_paulo(1, 8), sao_paulo(28, 8))
        ]

    def test_a_product_without_points_is_absent(self) -> None:
        history = CollectionPriceHistory(ScriptedMediator(ListPriceHistory=Ok(()))).points(
            frozenset({PRODUCT}), sao_paulo(1, 8), sao_paulo(28, 8)
        )

        assert history == {}

    def test_a_failed_query_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot read the price history"):
            CollectionPriceHistory(ScriptedMediator(ListPriceHistory=Err(Failure()))).points(
                frozenset(), sao_paulo(1, 8), sao_paulo(28, 8)
            )


def a_summary(list_id: UUID, total: str, at: int, complete: bool = True) -> Any:
    return SimpleNamespace(
        buy_plan_id=uuid7(),
        shopping_list_id=list_id,
        created_at=sao_paulo(at, 8),
        is_complete=complete,
        real_total=Money.of(total),
    )


class TestSavedListPlans:
    def test_the_plans_of_a_list_come_newest_first_and_only_its_own(self) -> None:
        old, new = a_summary(LIST_ID, "10000.00", 20), a_summary(LIST_ID, "9650.00", 22, complete=False)
        foreign = a_summary(OTHER_LIST, "1.00", 23)
        mediator = ScriptedMediator(ListPlans=Ok((old, foreign, new)))

        plans = PlanningSavedListPlans(mediator).plans_of(LIST_ID)

        assert plans == (
            PlanRecord(new.buy_plan_id, sao_paulo(22, 8), False, Money.of("9650.00")),
            PlanRecord(old.buy_plan_id, sao_paulo(20, 8), True, Money.of("10000.00")),
        )

    def test_plans_made_at_the_same_instant_have_a_stable_order(self) -> None:
        first, second = a_summary(LIST_ID, "1.00", 20), a_summary(LIST_ID, "2.00", 20)
        mediator = ScriptedMediator(ListPlans=Ok((first, second)))
        reversed_mediator = ScriptedMediator(ListPlans=Ok((second, first)))

        assert PlanningSavedListPlans(mediator).plans_of(LIST_ID) == PlanningSavedListPlans(reversed_mediator).plans_of(
            LIST_ID
        )

    def test_a_list_without_plans_has_none(self) -> None:
        assert PlanningSavedListPlans(ScriptedMediator(ListPlans=Ok(()))).plans_of(LIST_ID) == ()

    def test_a_failed_read_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot read the plans"):
            PlanningSavedListPlans(ScriptedMediator(ListPlans=Err(Failure()))).plans_of(LIST_ID)

    def test_the_saved_lists_keep_their_order_and_names(self) -> None:
        views = (
            SimpleNamespace(shopping_list_id=OTHER_LIST, name="B"),
            SimpleNamespace(shopping_list_id=LIST_ID, name="A"),
        )
        adapter = PlanningSavedListPlans(ScriptedMediator(ListSavedShoppingLists=Ok(views)))

        assert adapter.saved_lists() == (SavedListRef(OTHER_LIST, "B"), SavedListRef(LIST_ID, "A"))

    def test_a_failed_list_read_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot read the saved lists"):
            PlanningSavedListPlans(ScriptedMediator(ListSavedShoppingLists=Err(Failure()))).saved_lists()


def an_order(source: str, codes: tuple[str, ...] = (), free_shipping: str | None = None) -> Any:
    return SimpleNamespace(
        source=source,
        coupons=tuple(SimpleNamespace(code=code, discount=Money.of("1.00")) for code in codes),
        free_shipping_coupon=free_shipping,
    )


class TestAppliedCoupons:
    def test_the_coupons_and_the_free_shipping_coupon_of_every_order_are_collected(self) -> None:
        plan = SimpleNamespace(source_orders=(an_order("Kabum", ("promo10",), "FRETE"), an_order("Pichau", ("X",))))
        mediator = ScriptedMediator(GetPlan=Ok(plan))

        uses = PlanningAppliedCoupons(mediator).of_plan(LIST_ID)

        assert mediator.sent == [GetPlan(LIST_ID)]
        assert uses == (
            CouponUse(CouponKey("kabum", "FRETE"), "Kabum", "FRETE"),
            CouponUse(CouponKey("kabum", "PROMO10"), "Kabum", "PROMO10"),
            CouponUse(CouponKey("pichau", "X"), "Pichau", "X"),
        )

    def test_the_same_coupon_on_two_orders_of_one_source_is_one_use(self) -> None:
        plan = SimpleNamespace(source_orders=(an_order("Mercado Livre", ("A",)), an_order("mercado livre", ("a",))))

        uses = PlanningAppliedCoupons(ScriptedMediator(GetPlan=Ok(plan))).of_plan(LIST_ID)

        assert [use.key for use in uses] == [CouponKey("mercado livre", "A")]

    def test_a_plan_without_coupons_applies_none(self) -> None:
        plan = SimpleNamespace(source_orders=(an_order("Kabum"),))

        assert PlanningAppliedCoupons(ScriptedMediator(GetPlan=Ok(plan))).of_plan(LIST_ID) == ()

    def test_a_failed_read_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot read the plan"):
            PlanningAppliedCoupons(ScriptedMediator(GetPlan=Err(Failure()))).of_plan(LIST_ID)


def a_coupon(source: str, code: str, *events: tuple[str, int]) -> Any:
    history = tuple(SimpleNamespace(kind=kind, at=sao_paulo(day, 15)) for kind, day in events)
    return SimpleNamespace(source=source, code=code, history=history)


class TestVerifiedCoupons:
    def verified(self, *coupons: Any, after_day: int = 21, until_day: int = 22) -> tuple[CouponUse, ...]:
        adapter = DiscountsVerifiedCoupons(ScriptedMediator(ListCoupons=Ok(coupons)))
        return adapter.verified_between(sao_paulo(after_day, 8), sao_paulo(until_day, 8))

    def test_a_verified_event_inside_the_window_counts(self) -> None:
        assert self.verified(a_coupon("Kabum", "promo10", ("added", 10), ("verified", 21))) == (
            CouponUse(CouponKey("kabum", "PROMO10"), "Kabum", "PROMO10"),
        )

    def test_only_a_verified_event_counts_not_an_added_or_failed_one(self) -> None:
        assert self.verified(a_coupon("Kabum", "A", ("added", 21)), a_coupon("Kabum", "B", ("failed", 21))) == ()

    def test_the_window_excludes_its_start_and_includes_its_end(self) -> None:
        coupon = SimpleNamespace(
            source="Kabum",
            code="A",
            history=(SimpleNamespace(kind="verified", at=sao_paulo(21, 8)),),
        )
        at_end = SimpleNamespace(
            source="Kabum", code="B", history=(SimpleNamespace(kind="verified", at=sao_paulo(22, 8)),)
        )
        just_after = SimpleNamespace(
            source="Kabum",
            code="C",
            history=(SimpleNamespace(kind="verified", at=sao_paulo(22, 8) + timedelta(microseconds=1)),),
        )

        assert [use.code for use in self.verified(coupon, at_end, just_after)] == ["B"]

    def test_a_coupon_verified_twice_is_one_use_and_the_result_is_sorted(self) -> None:
        uses = self.verified(
            a_coupon("Pichau", "Z", ("verified", 21)),
            a_coupon("Kabum", "A", ("verified", 21), ("verified", 22)),
            a_coupon("kabum", "a", ("verified", 21)),
        )

        assert [(use.key.source, use.code) for use in uses] == [("kabum", "A"), ("pichau", "Z")]

    def test_a_failed_read_is_an_exception(self) -> None:
        with pytest.raises(RuntimeError, match="cannot read the coupons"):
            DiscountsVerifiedCoupons(ScriptedMediator(ListCoupons=Err(Failure()))).verified_between(
                sao_paulo(21, 8), sao_paulo(22, 8)
            )
