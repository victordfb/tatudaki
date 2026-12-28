"""R1: adding, retargeting, removing a watchlist item (A1.1 to A1.4)."""

import logging
from collections.abc import Mapping
from uuid import UUID

import pytest

from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.commands.add_watchlist_item import (
    AddWatchlistItem,
    AlreadyOnWatchlist,
    InvalidTarget,
    ItemNotResolvable,
    WatchlistItemAdded,
)
from cava.core.watchlists.application.commands.remove_watchlist_item import (
    NotOnWatchlist,
    RemoveWatchlistItem,
    WatchlistItemRemoved,
)
from cava.core.watchlists.application.commands.set_watchlist_target import SetWatchlistTarget, WatchlistTargetSet
from cava.core.watchlists.application.handlers.add_watchlist_item_handler import AddWatchlistItemHandler
from cava.core.watchlists.application.handlers.remove_watchlist_item_handler import RemoveWatchlistItemHandler
from cava.core.watchlists.application.handlers.set_watchlist_target_handler import SetWatchlistTargetHandler
from cava.core.watchlists.application.ports.alert_gateway import PayloadValue
from cava.core.watchlists.application.ports.product_resolver import ResolvedProduct, UnresolvableProduct
from cava.core.watchlists.domain.watchlist_item import WatchlistItem
from cava.core.watchlists.infrastructure.in_memory import (
    FakeAlertGateway,
    FakeProductResolver,
    InMemoryWatchlistRepository,
)
from tests.monitoring_world import sao_paulo
from tests.watchlists_world import RTX, money

EAN = "7891234567895"
NOW = sao_paulo(28, 8)


class Fixture:
    def __init__(self, resolver: FakeProductResolver | None = None) -> None:
        self.items = InMemoryWatchlistRepository()
        self.resolver = resolver or FakeProductResolver({EAN: ResolvedProduct(RTX, created=True)})
        self.alerts = FakeAlertGateway()
        self.add = AddWatchlistItemHandler(self.items, self.resolver, FakeClock(NOW))
        self.set_target = SetWatchlistTargetHandler(self.items)
        self.remove = RemoveWatchlistItemHandler(self.items, self.alerts)


class TestAdd:
    def test_a_new_item_is_stored_with_its_target_and_the_instant_and_reports_the_created_product(self) -> None:
        fixture = Fixture()

        result = fixture.add.handle(AddWatchlistItem(ean=EAN, target_price=money("3500.00")))

        assert result == Ok(WatchlistItemAdded(RTX, product_created=True))
        assert isinstance(result, Ok)
        assert result.value.outcome == "item_added"
        assert fixture.items.get(RTX) == WatchlistItem(RTX, money("3500.00"), NOW)

    def test_the_identifiers_reach_the_resolver_untouched(self) -> None:
        fixture = Fixture()

        fixture.add.handle(AddWatchlistItem(ean=EAN, mpn="M", brand="B", model="X"))

        assert fixture.resolver.calls == [(EAN, "M", "B", "X")]

    def test_a_known_product_reports_it_was_not_created(self) -> None:
        fixture = Fixture(FakeProductResolver({EAN: ResolvedProduct(RTX, created=False)}))

        result = fixture.add.handle(AddWatchlistItem(ean=EAN))

        assert result == Ok(WatchlistItemAdded(RTX, product_created=False))

    def test_an_item_without_a_target_is_valid(self) -> None:
        fixture = Fixture()

        fixture.add.handle(AddWatchlistItem(ean=EAN))

        stored = fixture.items.get(RTX)
        assert stored is not None
        assert stored.target_price is None

    @pytest.mark.parametrize("rejection", ["identifier_conflict", "no_usable_identifier", "ambiguous_model"])
    def test_a_rejected_line_stores_nothing_and_carries_the_rejection_and_detail(self, rejection: str) -> None:
        fixture = Fixture(
            FakeProductResolver({EAN: UnresolvableProduct(rejection, "details")})  # type: ignore[arg-type]
        )

        result = fixture.add.handle(AddWatchlistItem(ean=EAN))

        assert result == Err(ItemNotResolvable(rejection, "details"))  # type: ignore[arg-type]
        assert fixture.items.list_all() == ()

    def test_the_error_message_falls_back_to_the_rejection(self) -> None:
        assert ItemNotResolvable("ambiguous_model", None).message == "the item cannot be identified: ambiguous_model"
        assert ItemNotResolvable("ambiguous_model", "two matches").message == "two matches"

    def test_adding_a_product_twice_is_refused_and_the_target_is_not_changed(self) -> None:
        fixture = Fixture()
        fixture.add.handle(AddWatchlistItem(ean=EAN, target_price=money("3500.00")))

        result = fixture.add.handle(AddWatchlistItem(ean=EAN, target_price=money("100.00")))

        assert result == Err(AlreadyOnWatchlist(RTX))
        stored = fixture.items.get(RTX)
        assert stored is not None
        assert stored.target_price == money("3500.00")
        assert str(RTX) in AlreadyOnWatchlist(RTX).message

    @pytest.mark.parametrize("target", ["0.00", "-1.00"])
    def test_a_target_that_is_not_positive_is_rejected_before_anything_is_resolved(self, target: str) -> None:
        fixture = Fixture()

        result = fixture.add.handle(AddWatchlistItem(ean=EAN, target_price=money(target)))

        assert result == Err(InvalidTarget(money(target)))
        assert fixture.resolver.calls == []
        assert fixture.items.list_all() == ()
        assert target in InvalidTarget(money(target)).message


class TestSetTarget:
    def stored(self, target: str | None = "3500.00") -> Fixture:
        fixture = Fixture()
        fixture.items.add(WatchlistItem(RTX, None if target is None else money(target), NOW))
        return fixture

    def test_the_target_is_changed(self) -> None:
        fixture = self.stored()

        result = fixture.set_target.handle(SetWatchlistTarget(RTX, money("3000.00")))

        assert result == Ok(WatchlistTargetSet(RTX, money("3000.00")))
        stored = fixture.items.get(RTX)
        assert stored is not None
        assert (stored.target_price, stored.added_at) == (money("3000.00"), NOW)

    def test_none_clears_the_target(self) -> None:
        fixture = self.stored()

        result = fixture.set_target.handle(SetWatchlistTarget(RTX, None))

        assert result == Ok(WatchlistTargetSet(RTX, None))
        stored = fixture.items.get(RTX)
        assert stored is not None
        assert stored.target_price is None

    def test_a_target_can_be_set_on_an_item_that_had_none(self) -> None:
        fixture = self.stored(None)

        fixture.set_target.handle(SetWatchlistTarget(RTX, money("1.00")))

        stored = fixture.items.get(RTX)
        assert stored is not None
        assert stored.target_price == money("1.00")

    @pytest.mark.parametrize("target", ["0.00", "-0.01"])
    def test_a_target_that_is_not_positive_is_rejected_and_the_old_one_stays(self, target: str) -> None:
        fixture = self.stored()

        result = fixture.set_target.handle(SetWatchlistTarget(RTX, money(target)))

        assert result == Err(InvalidTarget(money(target)))
        stored = fixture.items.get(RTX)
        assert stored is not None
        assert stored.target_price == money("3500.00")

    def test_an_unknown_product_is_not_on_the_watchlist(self) -> None:
        result = Fixture().set_target.handle(SetWatchlistTarget(RTX, money("1.00")))

        assert result == Err(NotOnWatchlist(RTX))
        assert str(RTX) in NotOnWatchlist(RTX).message

    def test_clearing_the_target_of_an_unknown_product_is_not_on_the_watchlist(self) -> None:
        assert Fixture().set_target.handle(SetWatchlistTarget(RTX, None)) == Err(NotOnWatchlist(RTX))


class TestRemove:
    def test_the_item_is_deleted_and_its_two_item_alerts_are_cleared(self) -> None:
        fixture = Fixture()
        fixture.items.add(WatchlistItem(RTX, money("3500.00"), NOW))
        fixture.alerts.open[("price_below_target", str(RTX))] = ("t", {})
        fixture.alerts.open[("price_90_day_low", str(RTX))] = ("t", {})
        fixture.alerts.open[("price_below_target", str(UUID(int=9)))] = ("t", {})
        fixture.alerts.open[("list_cheaper", str(RTX))] = ("t", {})

        result = fixture.remove.handle(RemoveWatchlistItem(RTX))

        assert result == Ok(WatchlistItemRemoved(RTX, 2))
        assert fixture.items.get(RTX) is None
        assert set(fixture.alerts.open) == {("price_below_target", str(UUID(int=9))), ("list_cheaper", str(RTX))}

    def test_an_item_without_open_alerts_reports_zero_cleared(self) -> None:
        fixture = Fixture()
        fixture.items.add(WatchlistItem(RTX, None, NOW))

        assert fixture.remove.handle(RemoveWatchlistItem(RTX)) == Ok(WatchlistItemRemoved(RTX, 0))

    def test_an_unknown_product_is_not_on_the_watchlist_and_clears_nothing(self) -> None:
        fixture = Fixture()
        fixture.alerts.open[("price_below_target", str(RTX))] = ("t", {})

        assert fixture.remove.handle(RemoveWatchlistItem(RTX)) == Err(NotOnWatchlist(RTX))
        assert ("price_below_target", str(RTX)) in fixture.alerts.open

    def test_a_failing_gateway_is_logged_and_does_not_undo_the_removal(self, caplog: pytest.LogCaptureFixture) -> None:
        class Broken(FakeAlertGateway):
            def clear_alert(self, alert_type: str, subject: str) -> bool:
                if alert_type == "price_below_target":
                    raise RuntimeError("alerts are down")
                return super().clear_alert(alert_type, subject)

            def raise_alert(
                self, alert_type: str, subject: str, title: str, payload: Mapping[str, PayloadValue]
            ) -> str:  # pragma: no cover
                raise AssertionError

        fixture = Fixture()
        fixture.alerts = Broken()
        fixture.remove = RemoveWatchlistItemHandler(fixture.items, fixture.alerts)
        fixture.items.add(WatchlistItem(RTX, None, NOW))
        fixture.alerts.open[("price_90_day_low", str(RTX))] = ("t", {})

        with caplog.at_level(logging.ERROR):
            result = fixture.remove.handle(RemoveWatchlistItem(RTX))

        assert result == Ok(WatchlistItemRemoved(RTX, 1))
        assert fixture.items.get(RTX) is None
        assert any("Could not clear" in record.getMessage() for record in caplog.records)
