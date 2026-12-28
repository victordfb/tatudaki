from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok
from cava.core.watchlists.application.commands.remove_watchlist_item import RemoveWatchlistItem
from tests.monitoring_world import sao_paulo
from tests.watchlists_stack import RTX_EAN, WatchlistStack

scenarios("watchlist_alerts.feature")


def reais(text: str) -> Money:
    return Money.of(Decimal(text.replace(",", "")))


@dataclass
class World:
    stack: WatchlistStack
    list_ids: dict[str, UUID] = field(default_factory=dict)
    product: UUID | None = None

    def the_product(self) -> UUID:
        assert self.product is not None
        return self.product


@pytest.fixture
def world(tmp_path: Path) -> World:
    stack = WatchlistStack(tmp_path / "cava.db")
    stack.start()
    return World(stack)


def a_saved_list(world: World, name: str, total: str) -> None:
    created, product = world.stack.saved_list_of_new_product(name)
    world.product, world.list_ids[name] = product, created.shopping_list_id
    world.stack.offer(product, str(reais(total).amount))
    # the plan that counts is the one the list is saved with: plan again now that the product has an offer
    from cava.core.planning.application.commands.replan_shopping_list import ReplanShoppingList

    replanned = world.stack.mediator.send(ReplanShoppingList(created.shopping_list_id))
    assert isinstance(replanned, Ok), replanned
    assert replanned.value.is_complete
    if not world.stack.coupon_catalog.coupons:
        assert replanned.value.real_total == reais(total)


@given(parsers.parse('the saved list "{name}" is priced at R$ {total} and its reference total is R$ {reference}'))
def saved_list_with_reference(world: World, name: str, total: str, reference: str) -> None:
    a_saved_list(world, name, total)
    world.stack.run()  # the first evaluation takes the reference from the oldest complete plan
    assert world.stack.references() == {world.list_ids[name]: reais(reference)}
    assert world.stack.alerts() == ()


@given(
    parsers.parse('the coupon "{code}" of Kabum, {percent:d}% off, is verified after that plan'),
)
def coupon_after_the_plan(world: World, code: str, percent: int) -> None:
    world.stack.clock.advance(timedelta(minutes=30))
    world.stack.verified_coupon(code, str(percent))


@given(
    parsers.parse(
        'the coupon "{code}" of Kabum, {percent:d}% off, is verified before the saved list "{name}" '
        "is planned with its part at R$ {total}"
    )
)
def coupon_before_the_plan(world: World, code: str, percent: int, name: str, total: str) -> None:
    world.stack.verified_coupon(code, str(percent))
    world.stack.clock.advance(timedelta(minutes=30))
    a_saved_list(world, name, total)


@when(parsers.parse("the next run re-optimizes the list to R$ {total}"))
@when(parsers.parse("the next run still sees the part of the list at R$ {total}"))
@when(parsers.parse("the next run sees the part of the list at R$ {total}"))
def next_run_replans(world: World, total: str) -> None:
    world.stack.offer(world.the_product(), str(reais(total).amount))
    world.stack.run()


@given(parsers.parse('"{name}" is on the watchlist with a target price of R$ {target}'))
def on_watchlist_with_target(world: World, name: str, target: str) -> None:
    world.product = world.stack.watch(RTX_EAN, str(reais(target).amount))


@given(parsers.parse('"{name}" is on the watchlist with {days:d} days of history at R$ {price}'))
def on_watchlist_with_history(world: World, name: str, days: int, price: str) -> None:
    world.product = world.stack.watch(RTX_EAN)
    start = world.stack.clock.now() - timedelta(days=days)
    world.stack.history(world.product, (start, str(reais(price).amount)))


@given(parsers.parse("the run at {hour:d}:00 sees it at R$ {price}"))
@when(parsers.parse("the run at {hour:d}:00 sees it at R$ {price}"))
def run_at(world: World, hour: int, price: str) -> None:
    stack = world.stack
    stack.clock.set(sao_paulo(28, hour))
    stack.offer(world.the_product(), str(reais(price).amount))
    stack.run(after=timedelta(0))


@when(parsers.parse('"{name}" is removed from the watchlist'))
def remove_from_watchlist(world: World, name: str) -> None:
    assert isinstance(world.stack.mediator.send(RemoveWatchlistItem(world.the_product())), Ok)


@then(parsers.parse('the in-app list has {count:d} open "{alert_type}" alert titled "{title}"'))
def open_alert_titled(world: World, count: int, alert_type: str, title: str) -> None:
    alerts = world.stack.alerts(alert_type, open_only=True)
    assert [a.title for a in alerts] == [title] * count


@then(parsers.parse('the in-app list has {count:d} "{alert_type}" alert, cleared'))
def alerts_cleared(world: World, count: int, alert_type: str) -> None:
    alerts = world.stack.alerts(alert_type)
    assert len(alerts) == count
    assert all(a.cleared_at is not None for a in alerts)


@then(parsers.re(r'the in-app list has (?P<count>\d+) "(?P<alert_type>[a-z_0-9]+)" alerts?$'))
def alert_count(world: World, count: str, alert_type: str) -> None:
    assert len(world.stack.alerts(alert_type)) == int(count)


@then(parsers.parse('the reference total of "{name}" is R$ {total}'))
def reference_is(world: World, name: str, total: str) -> None:
    assert world.stack.references() == {world.list_ids[name]: reais(total)}


@then(parsers.re(r"the Windows channel received (?P<count>\d+) alerts?$"))
def windows_received(world: World, count: str) -> None:
    assert len(world.stack.channel.sent) == int(count)
