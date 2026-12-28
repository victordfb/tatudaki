"""The watchlist alerts through `build_mediator`, SQLite, the monitoring run and the alerts channels."""

import logging
from datetime import timedelta
from pathlib import Path
from uuid import UUID, uuid7

import pytest

from cava.core.alerts.application.commands.raise_alert import RaiseAlert
from cava.core.alerts.application.queries.list_alerts import InvalidAlertQuery, ListAlerts
from cava.core.alerts.infrastructure.connector_alert_listener import ConnectorAlertListener
from cava.core.collection.application.queries.list_price_history import ListPriceHistory
from cava.core.monitoring.application.queries.list_monitoring_runs import ListMonitoringRuns
from cava.core.monitoring.infrastructure.composite_run_listener import CompositeRunListener
from cava.core.planning.application.queries.list_best_offers import ListBestOffers
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.commands.add_watchlist_item import (
    AddWatchlistItem,
    AlreadyOnWatchlist,
    InvalidTarget,
    ItemNotResolvable,
)
from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import EvaluateWatchlistAlerts
from cava.core.watchlists.application.commands.remove_watchlist_item import (
    NotOnWatchlist,
    RemoveWatchlistItem,
    WatchlistItemRemoved,
)
from cava.core.watchlists.application.commands.set_watchlist_target import SetWatchlistTarget, WatchlistTargetSet
from cava.core.watchlists.application.queries.list_watchlists import ListWatchlists
from cava.core.watchlists.infrastructure.watchlist_alert_listener import WatchlistAlertListener
from tests.monitoring_world import RecordingListener, sao_paulo
from tests.watchlists_stack import RTX_EAN, WatchlistStack

BELOW, LOW, CHEAPER, COUPON = "price_below_target", "price_90_day_low", "list_cheaper", "coupon_lowers_list"


@pytest.fixture
def stack(tmp_path: Path) -> WatchlistStack:
    created = WatchlistStack(tmp_path / "cava.db")
    created.start()
    return created


def test_every_watchlist_message_is_registered(stack: WatchlistStack) -> None:
    mediator = stack.mediator
    product = stack.watch(target="3500.00")

    assert mediator.send(AddWatchlistItem(ean=RTX_EAN)) == Err(AlreadyOnWatchlist(product))
    assert mediator.send(SetWatchlistTarget(product, Money.of("3000.00"))) == Ok(
        WatchlistTargetSet(product, Money.of("3000.00"))
    )
    assert isinstance(mediator.send(ListWatchlists()), Ok)
    assert isinstance(mediator.send(EvaluateWatchlistAlerts(sao_paulo(28, 8))), Ok)
    assert mediator.send(RemoveWatchlistItem(product)) == Ok(WatchlistItemRemoved(product, 0))
    assert mediator.send(RemoveWatchlistItem(product)) == Err(NotOnWatchlist(product))
    assert mediator.send(ListBestOffers(frozenset(), sao_paulo(28, 8))) == Ok(())
    assert mediator.send(ListPriceHistory(frozenset(), sao_paulo(1, 8), sao_paulo(28, 8))) == Ok(())
    assert mediator.send(ListAlerts(alert_type="nope")) == Err(InvalidAlertQuery(("unknown alert type 'nope'",)))


def test_adding_an_unknown_item_creates_and_watches_the_product_and_a_bad_line_is_rejected(
    stack: WatchlistStack,
) -> None:
    added = stack.mediator.send(AddWatchlistItem(ean=RTX_EAN, target_price=Money.of("3500.00")))
    rejected = stack.mediator.send(AddWatchlistItem(brand="AMD"))
    invalid = stack.mediator.send(AddWatchlistItem(ean="7891234567895", target_price=Money.of("0.00")))

    assert isinstance(added, Ok)
    assert added.value.product_created is True
    assert isinstance(rejected, Err)
    assert isinstance(rejected.error, ItemNotResolvable)
    assert rejected.error.rejection == "no_usable_identifier"
    assert invalid == Err(InvalidTarget(Money.of("0.00")))
    [item] = stack.watchlists().items
    assert (item.product_id, item.target_price) == (added.value.product_id, Money.of("3500.00"))


def test_a_known_product_is_not_created_again(stack: WatchlistStack) -> None:
    first = stack.watch()
    stack.mediator.send(RemoveWatchlistItem(first))

    again = stack.mediator.send(AddWatchlistItem(ean=RTX_EAN))

    assert isinstance(again, Ok)
    assert (again.value.product_id, again.value.product_created) == (first, False)


def test_a_run_raises_the_below_target_alert_once_through_sqlite_and_the_channel(stack: WatchlistStack) -> None:
    product = stack.watch(target="3500.00")
    stack.offer(product, "3499.90")
    stack.run(after=timedelta(0))
    stack.offer(product, "3450.00")
    stack.run()

    [alert] = stack.alerts(BELOW)
    assert alert.subject == str(product)
    assert alert.title.endswith("abaixo do preço-alvo (R$ 3.499,90)")
    assert alert.cleared_at is None
    assert [(d.channel_id, d.status) for d in alert.deliveries] == [("windows", "sent")]
    assert len(stack.channel.sent) == 1


def test_the_alert_is_cleared_when_the_price_goes_back_up_and_raised_again_on_a_new_drop(
    stack: WatchlistStack,
) -> None:
    product = stack.watch(target="3500.00")
    stack.offer(product, "3400.00")
    stack.run()
    stack.offer(product, "3600.00")
    stack.run()
    cleared = stack.alerts(BELOW)
    stack.offer(product, "3300.00")
    stack.run()

    assert [a.cleared_at is not None for a in cleared] == [True]
    assert sorted(a.cleared_at is None for a in stack.alerts(BELOW)) == [False, True]
    assert len(stack.channel.sent) == 2


def test_a_run_without_a_fresh_price_leaves_the_alert_alone(stack: WatchlistStack) -> None:
    product = stack.watch(target="3500.00")
    stack.offer(product, "3400.00")
    stack.run()

    stack.no_offers()
    stack.run()

    [alert] = stack.alerts(BELOW)
    assert alert.cleared_at is None


def test_a_stale_offer_is_no_fresh_price(stack: WatchlistStack) -> None:
    product = stack.watch(target="3500.00")
    stack.offer(product, "3400.00", seen_at=stack.clock.now() - timedelta(hours=30))

    stack.run()

    assert stack.alerts() == ()
    assert stack.watchlists().items[0].best_price is None


def test_ten_days_of_history_raises_no_low_alert_and_fourteen_days_does(stack: WatchlistStack) -> None:
    short = stack.watch()
    stack.history(short, (sao_paulo(18, 8), "3600.00"))
    stack.offer(short, "3500.00")
    stack.run(after=timedelta(0))
    assert stack.alerts(LOW) == ()

    long = stack.watch("0730143314442")
    stack.history(long, (sao_paulo(14, 8), "3600.00"))
    stack.offer(long, "3500.00")
    stack.run(after=timedelta(0))

    [alert] = stack.alerts(LOW)
    assert alert.subject == str(long)
    assert alert.payload["previous_low"] == "3600.00"
    assert alert.payload["history_days"] == 14


def test_the_list_cheaper_alert_comes_with_the_reference_and_the_issue_title(stack: WatchlistStack) -> None:
    product = stack.watch()
    stack.offer(product, "10000.00")
    created = stack.saved_list("3 PCs", product)
    stack.run()
    assert stack.references() == {created.shopping_list_id: Money.of("10000.00")}

    stack.offer(product, "9650.00")
    stack.run()

    [alert] = stack.alerts(CHEAPER)
    assert (alert.subject, alert.title) == (str(created.shopping_list_id), "3 PCs: lista 3,5% mais barata")
    assert alert.payload["percent"] == "3.5"
    assert stack.references() == {created.shopping_list_id: Money.of("9650.00")}


def test_a_two_percent_drop_alerts_nothing(stack: WatchlistStack) -> None:
    product = stack.watch()
    stack.offer(product, "10000.00")
    created = stack.saved_list("3 PCs", product)
    stack.run()

    stack.offer(product, "9800.00")
    stack.run()

    assert stack.alerts(CHEAPER) == ()
    assert stack.references() == {created.shopping_list_id: Money.of("10000.00")}


def test_a_coupon_verified_between_the_plans_and_applied_by_the_new_one_lowers_the_list(
    stack: WatchlistStack,
) -> None:
    product = stack.watch()
    stack.offer(product, "10000.00")
    created = stack.saved_list("3 PCs", product)
    stack.clock.advance(timedelta(hours=1))
    stack.verified_coupon("promo10")
    stack.offer(product, "10000.00")

    stack.run()

    [alert] = stack.alerts(COUPON)
    assert alert.subject == f"{created.shopping_list_id}|kabum|PROMO10"
    assert alert.title == 'Cupom PROMO10 (Kabum) baixou a lista "3 PCs"'
    assert (alert.payload["previous_total"], alert.payload["new_total"]) == ("10000.00", "9000.00")
    assert len(stack.channel.sent) == len(stack.alerts())


def test_a_coupon_verified_before_the_first_plan_is_not_new(stack: WatchlistStack) -> None:
    product = stack.watch()
    stack.offer(product, "10000.00")
    stack.verified_coupon("promo10")
    stack.clock.advance(timedelta(hours=1))
    stack.saved_list("3 PCs", product)
    stack.offer(product, "10000.00")

    stack.run()

    assert stack.alerts(COUPON) == ()


def test_removing_an_item_clears_its_open_alerts_through_the_alerts_context(stack: WatchlistStack) -> None:
    product = stack.watch(target="3500.00")
    stack.offer(product, "3400.00")
    stack.run()

    removed = stack.mediator.send(RemoveWatchlistItem(product))

    assert removed == Ok(WatchlistItemRemoved(product, 1))
    [alert] = stack.alerts(BELOW)
    assert alert.cleared_at is not None
    stack.run()
    assert len(stack.alerts(BELOW)) == 1


def test_the_connector_alerts_and_the_watchlist_alerts_come_from_the_same_run(tmp_path: Path) -> None:
    stack = WatchlistStack(tmp_path / "both.db")
    stack.blocked_source = True
    stack.start()
    product = stack.watch(target="3500.00")
    stack.offer(product, "3400.00")

    stack.run()

    runs = stack.mediator.send(ListMonitoringRuns())
    assert isinstance(runs, Ok)
    assert runs.value[0].status == "partially_failed"
    assert sorted(a.type for a in stack.alerts()) == ["connector_blocked", BELOW]
    assert len(stack.channel.sent) == 2


def test_an_explicit_run_listener_replaces_the_whole_composition(tmp_path: Path) -> None:
    listener = RecordingListener()
    other = WatchlistStack(tmp_path / "other.db")
    other.run_listener = listener
    other.start()
    product = other.watch(target="3500.00")
    other.offer(product, "3400.00")

    other.run()

    assert len(listener.told) == 1
    assert other.alerts() == ()


def test_a_failing_watchlist_listener_does_not_hide_the_connector_alerts_nor_change_the_run(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    watch_stack = WatchlistStack(tmp_path / "broken.db")
    watch_stack.start()
    watch_stack.watch(target="3500.00")
    from sqlalchemy import text

    with watch_stack.engine.begin() as connection:
        connection.execute(text("DROP TABLE watchlist_items"))

    with caplog.at_level(logging.ERROR):
        run = watch_stack.run()

    assert run.status == "running"
    assert any("Could not evaluate the alerts" in record.getMessage() for record in caplog.records)


def test_listing_the_watchlists_shows_items_and_saved_lists_together(stack: WatchlistStack) -> None:
    product = stack.watch(target="3500.00")
    stack.offer(product, "3400.00")
    stack.history(product, (sao_paulo(1, 8), "3700.00"), (sao_paulo(10, 8), "3600.00"))
    created = stack.saved_list("3 PCs", product)
    stack.run()

    view = stack.watchlists()

    [item] = view.items
    assert (item.best_price, item.best_source, item.low_90_days, item.below_target) == (
        Money.of("3400.00"),
        "Kabum",
        Money.of("3600.00"),
        True,
    )
    assert item.history_days == 27
    [saved] = view.saved_lists
    assert (saved.shopping_list_id, saved.name, saved.reference_total, saved.reference_kind) == (
        created.shopping_list_id,
        "3 PCs",
        Money.of("3400.00"),
        "first_plan",
    )


def test_the_default_listener_is_the_connector_listener_then_the_watchlist_listener(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import cava.app.composition_root as root

    given: list[object] = []
    original = root._register_monitoring

    def spy(*args: object, **kwargs: object) -> None:
        given.extend(args)
        original(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(root, "_register_monitoring", spy)

    WatchlistStack(tmp_path / "spy.db").start()

    [composite] = [a for a in given if isinstance(a, CompositeRunListener)]
    assert [type(listener) for listener in composite._listeners] == [ConnectorAlertListener, WatchlistAlertListener]


def test_raise_alert_still_accepts_a_watchlist_type_directly(stack: WatchlistStack) -> None:
    raised = stack.mediator.send(RaiseAlert(LOW, str(uuid7()), "t", {"price": "1.00"}))

    assert isinstance(raised, Ok)
    assert raised.value.outcome == "raised"
    assert UUID(stack.alerts(LOW)[0].subject)
