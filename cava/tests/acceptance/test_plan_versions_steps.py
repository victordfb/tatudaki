from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.planning.application.commands.replan_shopping_list import ShoppingListNotReplannable
from cava.core.purchasing.application.commands.record_purchase import RecordPurchase
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.plan_versions_world import PlanVersionsWorld, a_failure, at

scenarios("plan_versions.feature")


@pytest.fixture
def world(tmp_path: Path) -> PlanVersionsWorld:
    return PlanVersionsWorld(tmp_path / "cava.db")


def names(text: str) -> list[str]:
    return [part.strip().strip('"') for part in text.replace(" and ", ",").split(",") if part.strip().strip('"')]


@given(parsers.parse("it is {hour:d}:{minute:d} on 28 December 2026"))
def it_is(world: PlanVersionsWorld, hour: int, minute: int) -> None:
    world.clock.set(at(hour, minute))


@given(parsers.parse('a {source} listing "{key}" of "{product}" at {price} seen {minutes:d} minutes ago'))
def a_listing(world: PlanVersionsWorld, source: str, key: str, product: str, price: str, minutes: int) -> None:
    world.offer(key, source, product, price, age=timedelta(minutes=minutes))


@given(
    parsers.parse(
        'a {source} listing "{key}" of "{product}" at {price} seen {minutes:d} minutes ago with stock {stock:d}'
    )
)
def a_listing_with_stock(
    world: PlanVersionsWorld, source: str, key: str, product: str, price: str, minutes: int, stock: int
) -> None:
    world.offer(key, source, product, price, age=timedelta(minutes=minutes), stock=stock)


@given(parsers.parse('the listing "{key}" now costs {price} when read again'))
def costs_when_read_again(world: PlanVersionsWorld, key: str, price: str) -> None:
    world.offers[key].price = price


@given(parsers.parse('the refresh of the listing "{key}" fails'))
def refresh_fails(world: PlanVersionsWorld, key: str) -> None:
    world.offers[key].refresh_failure = a_failure(FailureKind.TIMEOUT)


@given(parsers.parse("{source} needs a human check"))
def needs_a_human(world: PlanVersionsWorld, source: str) -> None:
    world.block(source)


@given(parsers.parse("Pichau needs {days:d} business days to deliver"))
def pichau_is_slow(world: PlanVersionsWorld, days: int) -> None:
    world.pichau_needs(days)


@given(parsers.parse('the verified coupon "{code}" of {discount} at Kabum expiring at {hour:d}:{minute:d}'))
def a_coupon(world: PlanVersionsWorld, code: str, discount: str, hour: int, minute: int) -> None:
    world.coupon(code, discount, at(hour, minute))


@given(parsers.parse('the purchase list "{name}" for {products} is planned'))
@when(parsers.parse('the purchase list "{name}" for {products} is planned'))
def a_purchase_list(world: PlanVersionsWorld, name: str, products: str) -> None:
    world.plan(name, *((product, product) for product in names(products)))


@given(parsers.parse('the purchase list "{name}" due by {day:d} January 2027 for "{product}" is planned'))
def a_purchase_list_with_a_deadline(world: PlanVersionsWorld, name: str, product: str, day: int) -> None:
    world.plan(name, (product, product), deadline=date(2027, 1, day))


@when(parsers.parse('the quote list "{name}" for "{product}" is planned'))
def a_quote_list(world: PlanVersionsWorld, name: str, product: str) -> None:
    world.plan(name, (product, product), mode="quote")


@given(parsers.parse('the list "{name}" is marked to buy'))
@when(parsers.parse('the list "{name}" is marked to buy'))
def marked_to_buy(world: PlanVersionsWorld, name: str) -> None:
    world.mark(name)


@given(parsers.parse('order 1 of "{name}" is recorded as bought for {amount}'))
def order_bought(world: PlanVersionsWorld, name: str, amount: str) -> None:
    plan = world.summaries(name)[-1]
    result = world.mediator.send(RecordPurchase(plan.buy_plan_id, 1, Money.of(amount), "victor"))
    assert isinstance(result, Ok), result


@when(parsers.parse('the {hour:d}:{minute:d} run finds {source} listing "{key}" at {price}'))
def run_finds_price(world: PlanVersionsWorld, hour: int, minute: int, source: str, key: str, price: str) -> None:
    world.run(hour, minute, source, key, price=price)


@when(parsers.parse('the {hour:d}:{minute:d} run finds {source} listing "{key}" out of stock'))
def run_finds_nothing_in_stock(world: PlanVersionsWorld, hour: int, minute: int, source: str, key: str) -> None:
    world.run(hour, minute, source, key, stock=0)


@then(parsers.parse('the Current plan of "{name}" is version {version:d} with real total {total}'))
def current_plan_is(world: PlanVersionsWorld, name: str, version: int, total: str) -> None:
    current = world.summaries(name)[-1]
    assert (current.version, current.status, current.real_total) == (version, "current", Money.of(total))


@then(parsers.parse('the run created version {version:d} of "{name}" with reasons "{reasons}"'))
def run_created(world: PlanVersionsWorld, version: int, name: str, reasons: str) -> None:
    result = world.results[name]
    assert isinstance(result, Ok), result
    assert (result.value.new_version, result.value.version, result.value.reasons) == (
        True,
        version,
        tuple(names(reasons)),
    )
    saved = [summary for summary in world.summaries(name) if summary.version == version]
    assert [summary.version_reasons for summary in saved] == [tuple(names(reasons))]


@then(parsers.parse('the run created no new version of "{name}" and points at version {version:d} costing {total}'))
def run_created_nothing(world: PlanVersionsWorld, name: str, version: int, total: str) -> None:
    result = world.results[name]
    assert isinstance(result, Ok), result
    assert (result.value.new_version, result.value.version, result.value.reasons) == (False, version, ())
    assert result.value.real_total == Money.of(total)
    [pointed] = [summary for summary in world.summaries(name) if summary.buy_plan_id == result.value.buy_plan_id]
    assert (pointed.version, pointed.status) == (version, "current")


@then(parsers.parse('version {version:d} of "{name}" is {status} with real total {total}'))
def version_is(world: PlanVersionsWorld, version: int, name: str, status: str, total: str) -> None:
    [summary] = [summary for summary in world.summaries(name) if summary.version == version]
    assert (summary.status, summary.real_total) == (status, Money.of(total))
    assert world.view(summary.buy_plan_id).status == status


@then(parsers.parse('"{name}" has {count:d} plans'))
def has_plans(world: PlanVersionsWorld, name: str, count: int) -> None:
    assert [summary.version for summary in world.summaries(name)] == list(range(1, count + 1))
    assert [summary.status for summary in world.summaries(name)].count("current") == 1


@then(
    parsers.parse(
        'a "plan_version" alert is open for "{name}" version {version:d} from {previous:d} with reasons "{reasons}"'
    )
)
def plan_version_alert(world: PlanVersionsWorld, name: str, version: int, previous: int, reasons: str) -> None:
    [alert] = world.alerts("plan_version", open_only=True)
    assert alert.subject == f"{world.list_id(name)}/v{version}"
    assert alert.title == f"New plan version: {name} (v{version})"
    assert alert.payload["version"] == version
    assert alert.payload["previous_version"] == previous
    assert alert.payload["reasons"] == ",".join(names(reasons))
    assert alert.payload["shopping_list_id"] == str(world.list_id(name))
    assert world.channel.sent[-1].type.value == "plan_version"


@then(parsers.parse('the plan_version alert of "{name}" version {version:d} has real totals {before} and {after}'))
def plan_version_totals(world: PlanVersionsWorld, name: str, version: int, before: str, after: str) -> None:
    [alert] = world.alerts("plan_version")
    assert (alert.payload["previous_real_total"], alert.payload["real_total"]) == (before, after)
    assert Decimal(str(alert.payload["previous_real_total"])) == Decimal(before)


@then(parsers.parse('the list "{name}" has {count:d} alerts of type "{alert_type}"'))
def alerts_of_type(world: PlanVersionsWorld, name: str, count: int, alert_type: str) -> None:
    mine = [alert for alert in world.alerts(alert_type) if str(world.list_id(name)) in alert.subject]
    assert len(mine) == count


@then(parsers.parse('the list "{name}" has {count:d} open alerts of type "{alert_type}"'))
def open_alerts_of_type(world: PlanVersionsWorld, name: str, count: int, alert_type: str) -> None:
    mine = [alert for alert in world.alerts(alert_type, open_only=True) if str(world.list_id(name)) in alert.subject]
    assert len(mine) == count


@then(parsers.parse('the plan_ready alert of "{name}" is titled "{title}"'))
def plan_ready_title(world: PlanVersionsWorld, name: str, title: str) -> None:
    [alert] = world.alerts("plan_ready")
    assert (alert.title, alert.subject) == (title, str(world.list_id(name)))


@then("the collection read no listing again")
def read_nothing(world: PlanVersionsWorld) -> None:
    assert world.refreshed_keys() == []


@then(parsers.parse('the collection read again exactly the listings "{keys}"'))
def read_again(world: PlanVersionsWorld, keys: str) -> None:
    assert sorted(world.refreshed_keys()) == sorted(names(keys))


@then(parsers.parse('the Current plan of "{name}" has a refresh note of no failed sources and no notice'))
def refreshed_fine(world: PlanVersionsWorld, name: str) -> None:
    view = world.view(world.summaries(name)[-1].buy_plan_id)
    assert (view.refresh_failed_sources, view.refresh_notice) == ((), None)


@then(parsers.parse('the Current plan of "{name}" has no refresh note'))
def no_refresh_note(world: PlanVersionsWorld, name: str) -> None:
    view = world.view(world.summaries(name)[-1].buy_plan_id)
    assert (view.refresh_failed_sources, view.refresh_notice) == (None, None)


@then(parsers.parse('the Current plan of "{name}" failed to refresh "{sources}"'))
def failed_to_refresh(world: PlanVersionsWorld, name: str, sources: str) -> None:
    assert world.view(world.summaries(name)[-1].buy_plan_id).refresh_failed_sources == tuple(names(sources))


@then(parsers.parse('the notice of the Current plan of "{name}" is "{notice}"'))
def the_notice(world: PlanVersionsWorld, name: str, notice: str) -> None:
    assert world.view(world.summaries(name)[-1].buy_plan_id).refresh_notice == notice


@then(parsers.parse('the Current plan of "{name}" is incomplete'))
def is_incomplete(world: PlanVersionsWorld, name: str) -> None:
    assert world.summaries(name)[-1].is_complete is False


@then(parsers.parse('the Current plan of "{name}" meets its deadline'))
def meets_deadline(world: PlanVersionsWorld, name: str) -> None:
    assert world.summaries(name)[-1].deadline_met is True


@then(parsers.parse('the Current plan of "{name}" misses its deadline'))
def misses_deadline(world: PlanVersionsWorld, name: str) -> None:
    assert world.summaries(name)[-1].deadline_met is False


@then(parsers.parse('the re-plan of "{name}" was refused as frozen'))
def refused_as_frozen(world: PlanVersionsWorld, name: str) -> None:
    result = world.results[name]
    assert isinstance(result, Err)
    assert result.error == ShoppingListNotReplannable(world.list_id(name), "frozen")
