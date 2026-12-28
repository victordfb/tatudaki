from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from cava.core.alerts.application.commands.reconcile_connector_alerts import ReconcileConnectorAlerts
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.discounts.application.commands.add_cashback_rule import AddCashbackRule, RuleAdded
from cava.core.discounts.application.commands.add_coupon import AddCoupon
from cava.core.discounts.application.commands.set_cashback_enabled import CashbackSwitched, SetCashbackEnabled
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.discounts.application.queries.list_cashback_rules import CashbackRuleView, ListCashbackRules
from cava.core.discounts.application.queries.list_coupons import CouponView, ListCoupons
from cava.core.identification.application.commands.answer_review_item import AnswerReviewItem, ReviewItemOutdated
from cava.core.identification.application.commands.identify_product import IdentifyProduct
from cava.core.identification.application.queries.list_review_items import ListReviewItems
from cava.core.monitoring.application.queries.list_monitoring_runs import ListMonitoringRuns
from cava.core.monitoring.application.queries.list_search_texts import ListSearchTexts
from cava.core.shared_kernel.result import Err
from cava.desktop.cashback_model import CashbackForm
from cava.desktop.cashback_view_model import CashbackViewModel
from cava.desktop.coupons_model import CouponForm
from cava.desktop.coupons_view_model import CouponsViewModel
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.review_queue_view_model import ReviewQueueViewModel
from cava.desktop.sources_view_model import SourcesViewModel
from tests.desktop_review_world import (
    CHECKED,
    FakeLauncher,
    a_blocked_source,
    a_candidate,
    a_coupon,
    a_monitoring_run,
    a_review_item,
    a_rule,
    a_source,
    a_source_run,
    collected,
)
from tests.desktop_world import NOW, FakeMediator, a_clock

scenarios("desktop_review_sources.feature")

P1 = UUID("00000000-0000-0000-0000-0000000000c1")
TEXTS = ("ryzen 7 7800x3d", "ssd 1tb")
SOURCE_IDS = {"Mercado Livre": "mercado-livre", "Kabum": "kabum", "Pichau": "pichau"}


@dataclass
class Window:
    mediator: FakeMediator = field(default_factory=FakeMediator)
    launcher: FakeLauncher = field(default_factory=FakeLauncher)
    review: ReviewQueueViewModel | None = None
    sources: SourcesViewModel | None = None
    coupons: CouponsViewModel | None = None
    cashback: CashbackViewModel | None = None
    health: list[Any] = field(default_factory=list)
    shown: Any = None
    stored_coupons: list[CouponView] = field(default_factory=list)
    stored_rules: list[CashbackRuleView] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.mediator.reply(ListSearchTexts, TEXTS)
        self.mediator.reply(ListMonitoringRuns, ())
        self.mediator.reply(IdentifyProduct, object())
        self.mediator.reply(ReconcileConnectorAlerts, object())
        self.mediator.reply(ListCoupons, lambda _request: tuple(self.stored_coupons))
        self.mediator.reply(ListCashbackRules, lambda _request: tuple(self.stored_rules))
        self.mediator.reply(ListSourcesHealth, (a_source("kabum", "Kabum"),))

    def review_vm(self) -> ReviewQueueViewModel:
        if self.review is None:
            self.review = ReviewQueueViewModel(self.mediator, ImmediateDispatcher())
        return self.review

    def sources_vm(self) -> SourcesViewModel:
        if self.sources is None:
            self.sources = SourcesViewModel(self.mediator, ImmediateDispatcher(), self.launcher)
        return self.sources

    def coupons_vm(self) -> CouponsViewModel:
        if self.coupons is None:
            self.coupons = CouponsViewModel(self.mediator, ImmediateDispatcher(), "victor")
        return self.coupons

    def cashback_vm(self) -> CashbackViewModel:
        if self.cashback is None:
            self.cashback = CashbackViewModel(self.mediator, ImmediateDispatcher())
        return self.cashback


@pytest.fixture
def window() -> Window:
    return Window()


@given(parsers.parse("the clock is {text}"))
def _clock(text: str) -> None:
    assert text == "28/12/2026 14:30"
    assert a_clock().now() == NOW


@given(
    parsers.re(
        r"the review queue holds (?P<item>\w+) with the candidate (?P<product>\w+) found by (?P<how>EAN|text at \d+%)$"
    )
)
def _queue_with_candidate(window: Window, item: str, product: str, how: str) -> None:
    candidate = (
        a_candidate(product, "EAN", product_id=P1)
        if how == "EAN"
        else a_candidate(product, "TEXT", int(how.removeprefix("text at ").removesuffix("%")), P1)
    )
    _load_queue(window, a_review_item(item, candidates=(candidate,)))


@given(parsers.parse("the review queue holds {item} with no candidates"))
def _queue_without_candidates(window: Window, item: str) -> None:
    _load_queue(window, a_review_item(item, candidates=()))


def _load_queue(window: Window, shown: Any) -> None:
    window.shown = shown
    window.mediator.reply(ListReviewItems, (shown,), ())
    window.mediator.reply(ListSourcesHealth, (a_source("mercado-livre", "Mercado Livre"),))
    window.mediator.reply(AnswerReviewItem, object())
    window.review_vm().refresh()
    window.mediator.sent.clear()
    window.mediator.reply(ListReviewItems, ())


@given("the listing's codes changed so the answer will be refused as outdated")
def _codes_changed(window: Window) -> None:
    item = window.shown
    window.mediator.reply(AnswerReviewItem, Err(ReviewItemOutdated(item.item_id)))
    window.mediator.reply(ListReviewItems, (replace(item),))


@when(parsers.parse('Victor answers "{label}" for {item}'))
def _answers(window: Window, label: str, item: str) -> None:
    view_model = window.review_vm()
    row = next(row for row in view_model.rows if row.title == item)
    view_model.select(row.item_id)
    option = next(option for option in row.options if option.label.casefold() == label.casefold())
    view_model.answer(option)


@then(parsers.parse("the requests sent were {names} in that order"))
def _requests_sent(window: Window, names: str) -> None:
    expected = [name.strip() for name in names.replace(" and ", ", ").split(",")]
    assert [type(request).__name__ for request in window.mediator.sent] == expected


@then(parsers.parse('{item} was answered "{kind}" with the product of P1'))
def _answered_with(window: Window, item: str, kind: str) -> None:
    [answer] = window.mediator.sent_of(AnswerReviewItem)
    assert (answer.answer, answer.product_id) == (kind, P1)


@then(parsers.parse("the queue no longer shows {item}"))
def _queue_no_longer_shows(window: Window, item: str) -> None:
    assert item not in [row.title for row in window.review_vm().rows]


@then(parsers.parse('the screen says "{text}"'))
def _screen_says(window: Window, text: str) -> None:
    assert window.review_vm().message == text


@then("the queue was read again")
def _queue_read_again(window: Window) -> None:
    assert [type(request) for request in window.mediator.sent] == [AnswerReviewItem, ListReviewItems]


@then(parsers.parse('the answers offered for {item} are "{first}" and "{second}"'))
def _answers_offered(window: Window, item: str, first: str, second: str) -> None:
    row = next(row for row in window.review_vm().rows if row.title == item)
    assert [option.label for option in row.options] == [first, second]


@given(parsers.parse("{name} is Blocked with the reason human check"))
def _blocked(window: Window, name: str) -> None:
    assert name == "Mercado Livre"
    window.health = [a_blocked_source(), a_source("kabum", "Kabum")]
    window.mediator.reply(ListSourcesHealth, tuple(window.health))
    window.sources_vm().refresh()
    window.mediator.sent.clear()


@given("its visible browser is closed")
def _browser_closed(window: Window) -> None:
    window.launcher.open_now = False


@given("its visible browser is still open")
def _browser_open(window: Window) -> None:
    window.launcher.open_now = True


@given(parsers.parse("the next run of {name} will read {count:d} prices"))
def _next_run(window: Window, name: str, count: int) -> None:
    source_id = SOURCE_IDS[name]
    window.mediator.reply(CollectOffers, collected(a_source_run(source_id, snapshots=count)))
    window.mediator.reply(ListSourcesHealth, (a_source(source_id, name, "healthy", results=count),))


@given("a monitoring run is running")
def _monitoring_running(window: Window) -> None:
    window.mediator.reply(ListMonitoringRuns, (a_monitoring_run("running"),))
    window.mediator.reply(ListSourcesHealth, (a_source("kabum", "Kabum"),))
    window.sources_vm().refresh()
    window.mediator.sent.clear()


@when(parsers.parse('Victor clicks "{label}" for {name}'))
def _click(window: Window, label: str, name: str) -> None:
    source_id = SOURCE_IDS[name]
    if label == "Abrir navegador":
        window.sources_vm().open_browser(source_id)
    else:
        assert label == "Executar agora"
        window.sources_vm().run_now(source_id)


@then(parsers.parse('the browser was opened once for "{source_id}"'))
def _opened_once(window: Window, source_id: str) -> None:
    assert window.launcher.opened == [source_id]


@then(parsers.parse('the requests sent include CollectOffers for "{source_id}" with the monitor\'s search texts'))
def _collect_sent(window: Window, source_id: str) -> None:
    assert CollectOffers(searches=TEXTS, sources=(source_id,)) in window.mediator.sent


@then(parsers.re(r'(?P<name>Mercado Livre) shows "(?P<health>[^"]+)"$'))
def _shows_health(window: Window, name: str, health: str) -> None:
    row = next(row for row in window.sources_vm().rows if row.name == name)
    assert row.health_text == health


@then(parsers.parse('the row says "{text}"'))
def _row_says(window: Window, text: str) -> None:
    assert text in (window.sources_vm().row_message("mercado-livre") or "")


@then("no CollectOffers was sent")
def _no_collect(window: Window) -> None:
    assert window.mediator.sent_of(CollectOffers) == []


@then("the row says to close the browser")
def _row_close_browser(window: Window) -> None:
    assert "Feche o navegador" in (window.sources_vm().row_message("mercado-livre") or "")


@given(parsers.parse("the sources are {first} and {second}"))
def _sources_are(window: Window, first: str, second: str) -> None:
    window.mediator.reply(ListSourcesHealth, (a_source(SOURCE_IDS[first], first), a_source(SOURCE_IDS[second], second)))


@when(
    parsers.re(
        r'Victor adds a percent coupon "(?P<code>[^"]+)" of (?P<value>\d+)( with cap "(?P<cap>[^"]+)")?'
        r' for (?P<source>\w+)( expiring "(?P<expiry>[^"]+)")?$'
    )
)
def _adds_coupon(window: Window, code: str, value: str, cap: str | None, source: str, expiry: str | None) -> None:
    def stored(request: AddCoupon) -> UUID:
        coupon = a_coupon(request.code, uuid4(), request.source, "percent", str(request.percent), str(request.cap))
        window.stored_coupons.append(coupon)
        return coupon.coupon_id

    window.mediator.reply(AddCoupon, stored)
    form = CouponForm(source=source, code=code, value=value, cap=cap or "", expires_on=expiry or "")
    window.coupons_vm().add(form)


@when("Victor marks it as working at checkout")
def _verifies(window: Window) -> None:
    def verified(request: VerifyCoupon) -> object:
        window.stored_coupons[:] = [
            replace(coupon, verification="verified", verified_until=CHECKED) for coupon in window.stored_coupons
        ]
        return object()

    window.mediator.reply(VerifyCoupon, verified)
    window.coupons_vm().verify(window.stored_coupons[0].coupon_id)


@then(parsers.parse('AddCoupon and VerifyCoupon were sent with the operator "{operator}"'))
def _coupon_requests(window: Window, operator: str) -> None:
    [added] = window.mediator.sent_of(AddCoupon)
    [verified] = window.mediator.sent_of(VerifyCoupon)
    assert (added.recorded_by, verified.recorded_by) == (operator, operator)


@then(parsers.parse('the coupon row shows "{discount}" and "{verification}"'))
def _coupon_row(window: Window, discount: str, verification: str) -> None:
    [row] = window.coupons_vm().rows
    assert row.discount == discount
    assert row.verification.startswith(verification)


@then("no request was sent")
def _nothing_sent(window: Window) -> None:
    assert window.mediator.sent == []


@then("the screen says the percent must be between 0 and 100")
def _percent_error(window: Window) -> None:
    assert "entre 0 e 100" in (window.coupons_vm().error or "")


@when(
    parsers.re(
        r'Victor adds a portal rule for (?P<source>\w+) with provider "(?P<provider>[^"]+)"'
        r" at (?P<percent>[\d,]+) percent$"
    )
)
def _adds_rule(window: Window, source: str, provider: str, percent: str) -> None:
    def stored(request: AddCashbackRule) -> RuleAdded:
        window.stored_rules.append(a_rule(request.source, request.provider, percent=str(request.percent)))
        return RuleAdded(1)

    window.mediator.reply(AddCashbackRule, stored)
    window.cashback_vm().add(CashbackForm(source=source, provider=provider, percent=percent))


@when(parsers.parse('Victor switches "{provider}" off'))
def _switches_off(window: Window, provider: str) -> None:
    def switched(request: SetCashbackEnabled) -> CashbackSwitched:
        window.stored_rules[:] = [replace(rule, provider_enabled=False) for rule in window.stored_rules]
        return CashbackSwitched(request.provider, request.enabled, True)

    window.mediator.reply(SetCashbackEnabled, switched)
    window.cashback_vm().set_enabled(provider, False)


@then(parsers.parse('the rule row shows "{provider}" and "{status}"'))
def _rule_row(window: Window, provider: str, status: str) -> None:
    [row] = window.cashback_vm().rows
    assert provider in row.label
    assert row.status == status
