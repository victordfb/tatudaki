import logging
import sys
from collections.abc import Iterable, Sequence
from typing import NamedTuple, NoReturn

from sqlalchemy import Engine

from cava.app.alert_settings import AlertSettings
from cava.app.mediation import MediatrMediator
from cava.app.monitoring_settings import MonitoringSettings, default_monitoring_settings
from cava.core.alerts.application.commands.clear_alert import ClearAlert
from cava.core.alerts.application.commands.mark_alert_seen import MarkAlertSeen
from cava.core.alerts.application.commands.raise_alert import RaiseAlert
from cava.core.alerts.application.commands.reconcile_connector_alerts import ReconcileConnectorAlerts
from cava.core.alerts.application.commands.report_plan_state import ReportPlanState
from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler
from cava.core.alerts.application.handlers.list_alerts_handler import ListAlertsHandler
from cava.core.alerts.application.handlers.mark_alert_seen_handler import MarkAlertSeenHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.application.handlers.reconcile_connector_alerts_handler import ReconcileConnectorAlertsHandler
from cava.core.alerts.application.handlers.report_plan_state_handler import ReportPlanStateHandler
from cava.core.alerts.application.ports.alert_channel import AlertChannel
from cava.core.alerts.application.queries.list_alerts import ListAlerts
from cava.core.alerts.infrastructure.collection_connector_health import CollectionConnectorHealth
from cava.core.alerts.infrastructure.command_runner import SubprocessCommandRunner
from cava.core.alerts.infrastructure.connector_alert_listener import ConnectorAlertListener
from cava.core.alerts.infrastructure.persistence.sqlite_alert_repository import SqliteAlertRepository
from cava.core.alerts.infrastructure.windows_toast_channel import WindowsToastChannel
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.application.commands.quote_basket_shipping import QuoteBasketShipping
from cava.core.collection.application.handlers.collect_offers_handler import CollectOffersHandler
from cava.core.collection.application.handlers.list_price_history_handler import ListPriceHistoryHandler
from cava.core.collection.application.handlers.list_sources_health_handler import ListSourcesHealthHandler
from cava.core.collection.application.handlers.quote_basket_shipping_handler import QuoteBasketShippingHandler
from cava.core.collection.application.ports.source_connectors import SourceConnectors
from cava.core.collection.application.queries.list_price_history import ListPriceHistory
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.collection.domain.shipping import Cep
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.playwright_source_connectors import PlaywrightSourceConnectors
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_connector import AMAZON_BR, AmazonBrConnector
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KABUM, KabumConnector
from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_connector import (
    MAGAZINE_LUIZA,
    MagazineLuizaConnector,
)
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_connector import (
    MERCADO_LIVRE,
    MercadoLivreConnector,
)
from cava.core.collection.infrastructure.connectors.pichau.pichau_connector import PICHAU, PichauConnector
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_connector import TERABYTE, TerabyteConnector
from cava.core.collection.infrastructure.persistence.sqlite_collection_run_repository import (
    SqliteCollectionRunRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.collection.infrastructure.persistence.sqlite_shipping_quote_repository import (
    SqliteShippingQuoteRepository,
)
from cava.core.collection.infrastructure.persistence.sqlite_source_health_repository import (
    SqliteSourceHealthRepository,
)
from cava.core.discounts.application.commands.add_cashback_rule import AddCashbackRule
from cava.core.discounts.application.commands.add_coupon import AddCoupon
from cava.core.discounts.application.commands.collect_coupons import CollectCoupons
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.refresh_cashback_rules import RefreshCashbackRules
from cava.core.discounts.application.commands.set_cashback_enabled import SetCashbackEnabled
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.discounts.application.commands.verify_coupon_used import VerifyCouponUsed
from cava.core.discounts.application.handlers.add_cashback_rule_handler import AddCashbackRuleHandler
from cava.core.discounts.application.handlers.add_coupon_handler import AddCouponHandler
from cava.core.discounts.application.handlers.collect_coupons_handler import CollectCouponsHandler
from cava.core.discounts.application.handlers.list_cashback_rules_handler import ListCashbackRulesHandler
from cava.core.discounts.application.handlers.list_coupons_handler import ListCouponsHandler
from cava.core.discounts.application.handlers.mark_coupon_failed_handler import MarkCouponFailedHandler
from cava.core.discounts.application.handlers.refresh_cashback_rules_handler import RefreshCashbackRulesHandler
from cava.core.discounts.application.handlers.set_cashback_enabled_handler import SetCashbackEnabledHandler
from cava.core.discounts.application.handlers.verify_coupon_handler import VerifyCouponHandler
from cava.core.discounts.application.handlers.verify_coupon_used_handler import VerifyCouponUsedHandler
from cava.core.discounts.application.ports.cashback_providers import CashbackProviders
from cava.core.discounts.application.ports.coupon_provider import CouponProviderInfo, CouponProviders
from cava.core.discounts.application.queries.list_cashback_rules import ListCashbackRules
from cava.core.discounts.application.queries.list_coupons import ListCoupons
from cava.core.discounts.infrastructure.in_memory import InMemoryCashbackProviders
from cava.core.discounts.infrastructure.known_sources import SourceNames
from cava.core.discounts.infrastructure.persistence.sqlite_cashback_rule_repository import (
    SqliteCashbackRuleRepository,
)
from cava.core.discounts.infrastructure.persistence.sqlite_coupon_repository import SqliteCouponRepository
from cava.core.discounts.infrastructure.playwright_coupon_providers import PlaywrightCouponProviders
from cava.core.discounts.infrastructure.providers.meliuz.meliuz_cashback_provider import (
    MELIUZ,
    MeliuzCashbackProvider,
)
from cava.core.discounts.infrastructure.providers.pichau.pichau_coupon_provider import (
    PICHAU_PROMOTIONS,
    PichauCouponProvider,
)
from cava.core.discounts.infrastructure.providers.playwright_cashback_providers import (
    CashbackPortal,
    PlaywrightCashbackProviders,
)
from cava.core.identification.application.commands.answer_review_item import AnswerReviewItem
from cava.core.identification.application.commands.identify_product import IdentifyProduct
from cava.core.identification.application.commands.resolve_products import ResolveProducts
from cava.core.identification.application.handlers.answer_review_item_handler import AnswerReviewItemHandler
from cava.core.identification.application.handlers.find_products_handler import FindProductsHandler
from cava.core.identification.application.handlers.identify_product_handler import IdentifyProductHandler
from cava.core.identification.application.handlers.list_review_items_handler import ListReviewItemsHandler
from cava.core.identification.application.handlers.listing_judge import ListingJudge
from cava.core.identification.application.handlers.resolve_products_handler import ResolveProductsHandler
from cava.core.identification.application.queries.find_products import FindProducts
from cava.core.identification.application.queries.list_review_items import ListReviewItems
from cava.core.identification.domain.text_match import TextMatchPolicy
from cava.core.identification.infrastructure.brand_model_text_matcher import BrandModelTextMatcher
from cava.core.identification.infrastructure.codes_product_matcher import CodesProductMatcher
from cava.core.identification.infrastructure.collected_listings_adapter import CollectedListingsAdapter
from cava.core.identification.infrastructure.monitoring_product_watch import MonitoringProductWatch
from cava.core.identification.infrastructure.persistence.sqlite_match_decision_repository import (
    SqliteMatchDecisionRepository,
)
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.identification.infrastructure.persistence.sqlite_review_item_repository import (
    SqliteReviewItemRepository,
)
from cava.core.monitoring.application.commands.execute_monitoring_run import ExecuteMonitoringRun
from cava.core.monitoring.application.commands.run_monitoring_now import RunMonitoringNow
from cava.core.monitoring.application.commands.tick_schedule import TickSchedule
from cava.core.monitoring.application.handlers.execute_monitoring_run_handler import ExecuteMonitoringRunHandler
from cava.core.monitoring.application.handlers.list_monitoring_runs_handler import ListMonitoringRunsHandler
from cava.core.monitoring.application.handlers.list_search_texts_handler import ListSearchTextsHandler
from cava.core.monitoring.application.handlers.monitoring_run_starter import MonitoringRunStarter
from cava.core.monitoring.application.handlers.run_monitoring_now_handler import RunMonitoringNowHandler
from cava.core.monitoring.application.handlers.tick_schedule_handler import TickScheduleHandler
from cava.core.monitoring.application.ports.monitored_scope import OpenPurchaseLists
from cava.core.monitoring.application.ports.run_launcher import RunLauncher
from cava.core.monitoring.application.ports.run_listener import RunListener
from cava.core.monitoring.application.ports.scheduler import Scheduler
from cava.core.monitoring.application.queries.list_monitoring_runs import ListMonitoringRuns
from cava.core.monitoring.application.queries.list_search_texts import ListSearchTexts
from cava.core.monitoring.infrastructure.collection_offer_collection import CollectionOfferCollection
from cava.core.monitoring.infrastructure.composite_run_listener import CompositeRunListener
from cava.core.monitoring.infrastructure.identification_listing_identification import (
    IdentificationListingIdentification,
)
from cava.core.monitoring.infrastructure.identified_product_search_texts import IdentifiedProductSearchTexts
from cava.core.monitoring.infrastructure.in_app_scheduler import InAppScheduler
from cava.core.monitoring.infrastructure.monitored_scope import CompositeMonitoredScope
from cava.core.monitoring.infrastructure.persistence.sqlite_monitoring_run_repository import (
    SqliteMonitoringRunRepository,
)
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from cava.core.monitoring.infrastructure.planning_list_replanner import PlanningListReplanner
from cava.core.monitoring.infrastructure.planning_scope import PlanningSavedLists
from cava.core.monitoring.infrastructure.purchasing_open_lists import (
    PurchasingOpenPurchaseLists,
    ReplannableSavedLists,
)
from cava.core.monitoring.infrastructure.static_schedule_settings import StaticScheduleSettings
from cava.core.monitoring.infrastructure.threaded_run_launcher import ThreadedRunLauncher
from cava.core.monitoring.infrastructure.threading_run_gate import ThreadingRunGate
from cava.core.monitoring.infrastructure.threading_waiter import ThreadingWaiter
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan
from cava.core.planning.application.commands.replan_remaining import ReplanRemaining
from cava.core.planning.application.commands.replan_shopping_list import ReplanShoppingList
from cava.core.planning.application.handlers.coverage_report_handler import CoverageReportHandler
from cava.core.planning.application.handlers.create_buy_plan_handler import CreateBuyPlanHandler
from cava.core.planning.application.handlers.get_plan_handler import GetPlanHandler
from cava.core.planning.application.handlers.list_best_offers_handler import ListBestOffersHandler
from cava.core.planning.application.handlers.list_plans_handler import ListPlansHandler
from cava.core.planning.application.handlers.list_saved_shopping_lists_handler import ListSavedShoppingListsHandler
from cava.core.planning.application.handlers.read_shopping_list_handler import ReadShoppingListHandler
from cava.core.planning.application.handlers.replan_remaining_handler import ReplanRemainingHandler
from cava.core.planning.application.handlers.replan_shopping_list_handler import ReplanShoppingListHandler
from cava.core.planning.application.handlers.shopping_list_planner import ShoppingListPlanner
from cava.core.planning.application.ports.cashback_catalog import CashbackCatalog
from cava.core.planning.application.ports.coupon_catalog import CouponCatalog
from cava.core.planning.application.ports.coverage_sources import CoverageSources
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.ports.offer_refresher import OfferRefresher
from cava.core.planning.application.ports.plan_alerts import PlanAlerts
from cava.core.planning.application.ports.product_lookup import ProductLookup
from cava.core.planning.application.ports.product_resolver import ProductResolver
from cava.core.planning.application.ports.shipping_estimate_adjuster import ShippingEstimateAdjuster
from cava.core.planning.application.ports.shipping_quoter import ShippingQuoter
from cava.core.planning.application.queries.coverage_report import CoverageReport
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_best_offers import ListBestOffers
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.application.queries.list_saved_shopping_lists import ListSavedShoppingLists
from cava.core.planning.application.queries.read_shopping_list import ReadShoppingList
from cava.core.planning.domain.coupon import CouponPriceBaseRule
from cava.core.planning.domain.source_shipping import SourceShippingEstimate, SourceShippingRate
from cava.core.planning.infrastructure.alerting_plan_alerts import AlertingPlanAlerts
from cava.core.planning.infrastructure.collected_offer_catalog import CollectedOfferCatalog
from cava.core.planning.infrastructure.collected_offer_refresher import CollectedOfferRefresher
from cava.core.planning.infrastructure.collected_shipping_quoter import CollectedShippingQuoter
from cava.core.planning.infrastructure.csv_shopping_list_reader import CsvShoppingListReader
from cava.core.planning.infrastructure.discounts_cashback_catalog import DiscountsCashbackCatalog
from cava.core.planning.infrastructure.identified_product_lookup import IdentifiedProductLookup
from cava.core.planning.infrastructure.identified_product_resolver import IdentifiedProductResolver
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import (
    SqliteShoppingListRepository,
)
from cava.core.planning.infrastructure.purchasing_recorded_purchases import PurchasingRecordedPurchases
from cava.core.planning.infrastructure.recorded_shipping_estimates import RecordedShippingEstimates
from cava.core.planning.infrastructure.solver.highs_plan_solver import HighsPlanSolver
from cava.core.planning.infrastructure.source_names import RegisteredSourceNames
from cava.core.planning.infrastructure.stored_coupon_catalog import StoredCouponCatalog
from cava.core.purchasing.application.commands.dismiss_purchase_list import DismissPurchaseList
from cava.core.purchasing.application.commands.mark_list_to_buy import MarkListToBuy
from cava.core.purchasing.application.commands.record_arrival import RecordArrival
from cava.core.purchasing.application.commands.record_purchase import RecordPurchase
from cava.core.purchasing.application.handlers.dismiss_purchase_list_handler import DismissPurchaseListHandler
from cava.core.purchasing.application.handlers.get_purchase_status_handler import GetPurchaseStatusHandler
from cava.core.purchasing.application.handlers.list_purchase_lists_handler import ListPurchaseListsHandler
from cava.core.purchasing.application.handlers.mark_list_to_buy_handler import MarkListToBuyHandler
from cava.core.purchasing.application.handlers.record_arrival_handler import RecordArrivalHandler
from cava.core.purchasing.application.handlers.record_purchase_handler import RecordPurchaseHandler
from cava.core.purchasing.application.ports.purchase_list_alerts import PurchaseListAlerts
from cava.core.purchasing.application.queries.get_purchase_status import GetPurchaseStatus
from cava.core.purchasing.application.queries.list_purchase_lists import ListPurchaseLists
from cava.core.purchasing.infrastructure.alerting_purchase_list_alerts import AlertingPurchaseListAlerts
from cava.core.purchasing.infrastructure.collected_offer_limits import CollectedOfferLimits
from cava.core.purchasing.infrastructure.discounts_coupon_use_verifier import DiscountsCouponUseVerifier
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_list_repository import (
    SqlitePurchaseListRepository,
)
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_repository import SqlitePurchaseRepository
from cava.core.purchasing.infrastructure.planning_planned_plans import PlanningPlannedPlans
from cava.core.shared_kernel.business_calendar import BusinessCalendar
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.watchlists.application.commands.add_watchlist_item import AddWatchlistItem
from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import EvaluateWatchlistAlerts
from cava.core.watchlists.application.commands.remove_watchlist_item import RemoveWatchlistItem
from cava.core.watchlists.application.commands.set_watchlist_target import SetWatchlistTarget
from cava.core.watchlists.application.handlers.add_watchlist_item_handler import AddWatchlistItemHandler
from cava.core.watchlists.application.handlers.evaluate_watchlist_alerts_handler import EvaluateWatchlistAlertsHandler
from cava.core.watchlists.application.handlers.list_watchlists_handler import ListWatchlistsHandler
from cava.core.watchlists.application.handlers.remove_watchlist_item_handler import RemoveWatchlistItemHandler
from cava.core.watchlists.application.handlers.set_watchlist_target_handler import SetWatchlistTargetHandler
from cava.core.watchlists.application.handlers.watchlist_alert_evaluator import WatchlistAlertEvaluator
from cava.core.watchlists.application.queries.list_watchlists import ListWatchlists
from cava.core.watchlists.infrastructure.alerts_gateway import AlertsGateway
from cava.core.watchlists.infrastructure.collection_price_history import CollectionPriceHistory
from cava.core.watchlists.infrastructure.discounts_verified_coupons import DiscountsVerifiedCoupons
from cava.core.watchlists.infrastructure.identified_product_names import IdentifiedProductNames
from cava.core.watchlists.infrastructure.identified_product_resolver import (
    IdentifiedProductResolver as WatchlistProductResolver,
)
from cava.core.watchlists.infrastructure.persistence.sqlite_list_reference_repository import (
    SqliteListReferenceRepository,
)
from cava.core.watchlists.infrastructure.persistence.sqlite_watchlist_repository import SqliteWatchlistRepository
from cava.core.watchlists.infrastructure.planning_applied_coupons import PlanningAppliedCoupons
from cava.core.watchlists.infrastructure.planning_best_prices import PlanningBestPrices
from cava.core.watchlists.infrastructure.planning_saved_list_plans import PlanningSavedListPlans
from cava.core.watchlists.infrastructure.watchlist_alert_listener import WatchlistAlertListener

_NO_PORTALS = InMemoryCashbackProviders({})
_logger = logging.getLogger(__name__)


class IdentificationHandlers(NamedTuple):
    identify_product: IdentifyProductHandler
    resolve_products: ResolveProductsHandler
    find_products: FindProductsHandler
    products: SqliteProductRepository


class PlanningHandlers(NamedTuple):
    replan_shopping_list: ReplanShoppingListHandler
    list_saved_shopping_lists: ListSavedShoppingListsHandler


class PurchasingHandlers(NamedTuple):
    list_purchase_lists: ListPurchaseListsHandler


class _Stages(NamedTuple):
    collect_offers: CollectOffersHandler
    identification: IdentificationHandlers
    planning: PlanningHandlers
    purchasing: PurchasingHandlers


def build_mediator(
    *,
    engine: Engine,
    clock: Clock,
    offer_catalog: OfferCatalog,
    coupon_catalog: CouponCatalog,
    cashback_catalog: CashbackCatalog,
    source_connectors: SourceConnectors,
    text_match_policy: TextMatchPolicy | None = None,
    cashback_providers: CashbackProviders | None = None,
    coupon_providers: CouponProviders | None = None,
    shipping_quoter: ShippingQuoter | None = None,
    monitoring_settings: MonitoringSettings | None = None,
    run_launcher: RunLauncher | None = None,
    run_listener: RunListener | None = None,
    open_purchase_lists: OpenPurchaseLists | None = None,
    alert_channels: Sequence[AlertChannel] = (),
    offer_refresher: OfferRefresher | None = None,
) -> Mediator:
    mediator = MediatrMediator()
    # Each bounded context registers its handlers here as it arrives.
    identification = _register_product_identification(mediator, engine, clock, text_match_policy or TextMatchPolicy())
    planning = _register_buy_planning(
        mediator,
        engine,
        clock,
        offer_catalog,
        coupon_catalog,
        cashback_catalog,
        IdentifiedProductResolver(identification.resolve_products),
        shipping_quoter,
        IdentifiedProductLookup(identification.find_products),
        RegisteredSourceNames(source_connectors),
        offer_refresher,
        AlertingPlanAlerts(mediator),
    )
    collect_offers = _register_offer_collection(mediator, engine, clock, source_connectors)
    verify_coupon_used = _register_discounts(mediator, engine, clock, coupon_providers or _NoCouponProviders())
    _register_cashback_rules(mediator, engine, clock, source_connectors, cashback_providers or _NO_PORTALS)
    purchasing = _register_purchasing(mediator, engine, clock, verify_coupon_used, AlertingPurchaseListAlerts(mediator))
    alerts_listener = _register_alerts(mediator, engine, clock, alert_channels)
    watchlist_listener = _register_watchlists(mediator, engine, clock, identification)
    _register_monitoring(
        mediator,
        engine,
        clock,
        monitoring_settings or default_monitoring_settings(),
        run_launcher,
        run_listener or CompositeRunListener(alerts_listener, watchlist_listener),
        open_purchase_lists or PurchasingOpenPurchaseLists(purchasing.list_purchase_lists),
        _Stages(collect_offers, identification, planning, purchasing),
    )
    return mediator


def build_alert_channels(settings: AlertSettings, platform: str = sys.platform) -> tuple[AlertChannel, ...]:
    """The outbound channels the settings enable; the Windows one exists only on Windows."""
    channels: list[AlertChannel] = []
    for channel_id in settings.enabled_channels:
        if channel_id == WindowsToastChannel.channel_id:
            if platform == "win32":
                channels.append(WindowsToastChannel(SubprocessCommandRunner(), platform))
            else:
                _logger.warning("The alert channel '%s' is enabled but works only on Windows; skipped", channel_id)
    return tuple(channels)


def build_scheduler(mediator: Mediator, clock: Clock) -> Scheduler:
    """Starting it catches up when the last run is old; the app builds it once and stops it when it closes."""
    return InAppScheduler(mediator, clock, ThreadingWaiter())


def build_source_connectors(settings: BrowserSettings, clock: Clock) -> SourceConnectors:
    """Build it once and keep it while the app is open: it holds each source's wait between pages."""
    connectors = {
        KABUM: KabumConnector,
        PICHAU: PichauConnector,
        TERABYTE: TerabyteConnector,
        MERCADO_LIVRE: MercadoLivreConnector,
        AMAZON_BR: AmazonBrConnector,
        MAGAZINE_LUIZA: MagazineLuizaConnector,
    }
    return PlaywrightSourceConnectors(settings, clock, connectors)


def build_cashback_providers(settings: BrowserSettings, clock: Clock) -> CashbackProviders:
    """Build it once and keep it while the app is open: it holds each portal's wait between pages."""
    meliuz = CashbackPortal(MELIUZ, SourceId("meliuz"), MeliuzCashbackProvider)
    return PlaywrightCashbackProviders(settings, clock, (meliuz,))


def build_discounts_cashback_catalog(engine: Engine) -> CashbackCatalog:
    """Plans earn the cashback rules that were typed in or read from a portal."""
    return DiscountsCashbackCatalog(SqliteCashbackRuleRepository(engine))


def build_coupon_providers(settings: BrowserSettings, clock: Clock) -> CouponProviders:
    """Build it once and keep it while the app is open: it holds each provider's wait between pages."""
    return PlaywrightCouponProviders(settings, clock, {PICHAU_PROMOTIONS: PichauCouponProvider})


class _NoCouponProviders:
    def providers(self) -> tuple[CouponProviderInfo, ...]:
        return ()

    def open(self, provider_id: str) -> NoReturn:
        raise KeyError(provider_id)


def build_collected_offer_catalog(
    engine: Engine,
    sources: Iterable[Source],
    shipping_rates: Iterable[SourceShippingRate],
    shipping_estimates: Iterable[SourceShippingEstimate] = (),
    estimate_adjuster: ShippingEstimateAdjuster | None = None,
) -> OfferCatalog:
    """Plans from collected data; a plan that could buy at a source without shipping information is refused.

    The adjuster, when given, corrects the estimates with what recorded purchases really paid and waited."""
    return CollectedOfferCatalog(
        SqliteListingRepository(engine),
        SqliteSourceHealthRepository(engine),
        SqliteReviewItemRepository(engine),
        sources,
        shipping_rates,
        shipping_estimates,
        BusinessCalendar(),
        estimate_adjuster,
    )


def build_recorded_shipping_estimates(engine: Engine) -> ShippingEstimateAdjuster:
    """Shipping estimates corrected by the actuals of recorded purchases; the settings file is never rewritten."""
    return RecordedShippingEstimates(SqlitePurchaseRepository(engine))


def build_shipping_quoter(
    engine: Engine, source_connectors: SourceConnectors, workshop_cep: Cep, clock: Clock
) -> ShippingQuoter:
    """Plans quote the baskets they choose from the sites' calculators, always for the workshop CEP (BR-BP-36)."""
    quotes = QuoteBasketShippingHandler(source_connectors, SqliteShippingQuoteRepository(engine), clock)
    return CollectedShippingQuoter(SqliteListingRepository(engine), quotes, source_connectors.sources(), workshop_cep)


def build_offer_refresher(engine: Engine, source_connectors: SourceConnectors, clock: Clock) -> OfferRefresher:
    """Purchase plans read again the offers older than 2 h before they are solved (BR-BP-28)."""
    listings = SqliteListingRepository(engine)
    source_health = SqliteSourceHealthRepository(engine)
    collect_offers = CollectOffersHandler(
        source_connectors, listings, SqliteCollectionRunRepository(engine), source_health, clock
    )
    return CollectedOfferRefresher(listings, source_health, source_connectors, collect_offers, clock)


def build_stored_coupon_catalog(engine: Engine, price_bases: Iterable[CouponPriceBaseRule] = ()) -> CouponCatalog:
    """Plans with the coupons people entered; `AddCoupon`, `VerifyCoupon` and `MarkCouponFailed` change them."""
    return StoredCouponCatalog(SqliteCouponRepository(engine), price_bases)


def _register_discounts(
    mediator: MediatrMediator, engine: Engine, clock: Clock, coupon_providers: CouponProviders
) -> VerifyCouponUsedHandler:
    """Also returns the handler that Purchasing verifies a used coupon with."""
    coupons = SqliteCouponRepository(engine)
    mediator.register(CollectCoupons, CollectCouponsHandler(coupon_providers, coupons, clock))
    mediator.register(AddCoupon, AddCouponHandler(coupons, clock))
    mediator.register(VerifyCoupon, VerifyCouponHandler(coupons, clock))
    verify_coupon_used = VerifyCouponUsedHandler(coupons)
    mediator.register(VerifyCouponUsed, verify_coupon_used)
    mediator.register(MarkCouponFailed, MarkCouponFailedHandler(coupons, clock))
    mediator.register(ListCoupons, ListCouponsHandler(coupons, clock))
    return verify_coupon_used


def _register_purchasing(
    mediator: MediatrMediator,
    engine: Engine,
    clock: Clock,
    verify_coupon_used: VerifyCouponUsedHandler,
    purchase_list_alerts: PurchaseListAlerts,
) -> PurchasingHandlers:
    purchase_lists = SqlitePurchaseListRepository(engine)
    purchases = SqlitePurchaseRepository(engine)
    planned_plans = PlanningPlannedPlans(SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine))
    offer_limits = CollectedOfferLimits(SqliteListingRepository(engine))
    mediator.register(MarkListToBuy, MarkListToBuyHandler(purchase_lists, planned_plans, clock, purchase_list_alerts))
    mediator.register(
        RecordPurchase,
        RecordPurchaseHandler(
            purchase_lists,
            purchases,
            planned_plans,
            DiscountsCouponUseVerifier(verify_coupon_used),
            offer_limits,
            clock,
        ),
    )
    mediator.register(RecordArrival, RecordArrivalHandler(purchases, BusinessCalendar(), clock))
    mediator.register(DismissPurchaseList, DismissPurchaseListHandler(purchase_lists, clock))
    mediator.register(
        GetPurchaseStatus, GetPurchaseStatusHandler(purchase_lists, purchases, planned_plans, offer_limits, clock)
    )
    list_purchase_lists = ListPurchaseListsHandler(purchase_lists, purchases, planned_plans)
    mediator.register(ListPurchaseLists, list_purchase_lists)
    return PurchasingHandlers(list_purchase_lists)


def _register_buy_planning(
    mediator: MediatrMediator,
    engine: Engine,
    clock: Clock,
    offer_catalog: OfferCatalog,
    coupon_catalog: CouponCatalog,
    cashback_catalog: CashbackCatalog,
    product_resolver: ProductResolver,
    shipping_quoter: ShippingQuoter | None,
    product_lookup: ProductLookup,
    coverage_sources: CoverageSources,
    offer_refresher: OfferRefresher | None,
    plan_alerts: PlanAlerts,
) -> PlanningHandlers:
    shopping_lists = SqliteShoppingListRepository(engine)
    buy_plans = SqliteBuyPlanRepository(engine)
    solver = HighsPlanSolver()
    mediator.register(
        CreateBuyPlan,
        CreateBuyPlanHandler(
            shopping_lists,
            buy_plans,
            offer_catalog,
            coupon_catalog,
            cashback_catalog,
            solver,
            product_resolver,
            clock,
            shipping_quoter,
            offer_refresher,
        ),
    )
    planner = ShoppingListPlanner(
        offer_catalog, coupon_catalog, cashback_catalog, solver, shipping_quoter, offer_refresher
    )
    recorded_purchases = PurchasingRecordedPurchases(
        SqlitePurchaseListRepository(engine), SqlitePurchaseRepository(engine)
    )
    replan_shopping_list = ReplanShoppingListHandler(
        shopping_lists, buy_plans, planner, clock, recorded_purchases, plan_alerts
    )
    mediator.register(
        ReplanRemaining,
        ReplanRemainingHandler(shopping_lists, buy_plans, recorded_purchases, planner, clock, plan_alerts),
    )
    list_saved_shopping_lists = ListSavedShoppingListsHandler(shopping_lists)
    mediator.register(ReplanShoppingList, replan_shopping_list)
    mediator.register(ListSavedShoppingLists, list_saved_shopping_lists)
    mediator.register(ListPlans, ListPlansHandler(buy_plans, shopping_lists))
    mediator.register(ListBestOffers, ListBestOffersHandler(offer_catalog))
    mediator.register(GetPlan, GetPlanHandler(buy_plans, shopping_lists))
    mediator.register(ReadShoppingList, ReadShoppingListHandler(CsvShoppingListReader()))
    mediator.register(
        CoverageReport,
        CoverageReportHandler(CsvShoppingListReader(), product_lookup, offer_catalog, coverage_sources, clock),
    )
    return PlanningHandlers(replan_shopping_list, list_saved_shopping_lists)


def _register_offer_collection(
    mediator: MediatrMediator, engine: Engine, clock: Clock, source_connectors: SourceConnectors
) -> CollectOffersHandler:
    runs = SqliteCollectionRunRepository(engine)
    source_health = SqliteSourceHealthRepository(engine)
    collect_offers = CollectOffersHandler(
        source_connectors, SqliteListingRepository(engine), runs, source_health, clock
    )
    mediator.register(CollectOffers, collect_offers)
    mediator.register(ListSourcesHealth, ListSourcesHealthHandler(source_connectors, source_health, runs))
    mediator.register(ListPriceHistory, ListPriceHistoryHandler(SqliteListingRepository(engine)))
    mediator.register(
        QuoteBasketShipping,
        QuoteBasketShippingHandler(source_connectors, SqliteShippingQuoteRepository(engine), clock),
    )
    return collect_offers


def _register_product_identification(
    mediator: MediatrMediator, engine: Engine, clock: Clock, text_match_policy: TextMatchPolicy
) -> IdentificationHandlers:
    """Also returns the handlers that buy planning and monitoring work with."""
    listings = CollectedListingsAdapter(SqliteListingRepository(engine))
    products = SqliteProductRepository(engine)
    matcher = CodesProductMatcher(products)
    review_items = SqliteReviewItemRepository(engine)
    judge = ListingJudge(
        listings,
        products,
        matcher,
        BrandModelTextMatcher(products, text_match_policy),
        SqliteMatchDecisionRepository(engine),
        review_items,
        clock,
    )
    identify_product = IdentifyProductHandler(listings, judge)
    resolve_products = ResolveProductsHandler(
        products, matcher, MonitoringProductWatch(SqliteWatchedProductRepository(engine)), identify_product, clock
    )
    mediator.register(IdentifyProduct, identify_product)
    mediator.register(ResolveProducts, resolve_products)
    mediator.register(AnswerReviewItem, AnswerReviewItemHandler(review_items, products, listings, judge, clock))
    mediator.register(ListReviewItems, ListReviewItemsHandler(review_items, listings, products))
    find_products = FindProductsHandler(products, matcher)
    mediator.register(FindProducts, find_products)
    return IdentificationHandlers(identify_product, resolve_products, find_products, products)


def _register_cashback_rules(
    mediator: MediatrMediator,
    engine: Engine,
    clock: Clock,
    source_connectors: SourceConnectors,
    cashback_providers: CashbackProviders,
) -> None:
    rules = SqliteCashbackRuleRepository(engine)
    known_sources = SourceNames(source_connectors)
    mediator.register(AddCashbackRule, AddCashbackRuleHandler(rules, known_sources, clock))
    mediator.register(SetCashbackEnabled, SetCashbackEnabledHandler(rules, clock))
    mediator.register(
        RefreshCashbackRules, RefreshCashbackRulesHandler(rules, cashback_providers, known_sources, clock)
    )
    mediator.register(ListCashbackRules, ListCashbackRulesHandler(rules))


def _register_alerts(
    mediator: MediatrMediator, engine: Engine, clock: Clock, channels: Sequence[AlertChannel]
) -> ConnectorAlertListener:
    """Also returns the listener that raises the connector alerts after each monitoring run."""
    alerts = SqliteAlertRepository(engine)
    raise_alert = RaiseAlertHandler(alerts, channels, clock)
    clear_alert = ClearAlertHandler(alerts, clock)
    mediator.register(RaiseAlert, raise_alert)
    mediator.register(ClearAlert, clear_alert)
    mediator.register(MarkAlertSeen, MarkAlertSeenHandler(alerts, clock))
    mediator.register(ListAlerts, ListAlertsHandler(alerts))
    reconcile = ReconcileConnectorAlertsHandler(raise_alert, clear_alert, CollectionConnectorHealth(mediator))
    mediator.register(ReconcileConnectorAlerts, reconcile)
    mediator.register(ReportPlanState, ReportPlanStateHandler(raise_alert, clear_alert))
    return ConnectorAlertListener(reconcile)


def _register_watchlists(
    mediator: MediatrMediator, engine: Engine, clock: Clock, identification: IdentificationHandlers
) -> WatchlistAlertListener:
    """Also returns the listener that evaluates the watchlist alerts after each monitoring run."""
    items = SqliteWatchlistRepository(engine)
    references = SqliteListReferenceRepository(engine)
    plans = PlanningSavedListPlans(mediator)
    alerts = AlertsGateway(mediator)
    best_prices = PlanningBestPrices(mediator)
    price_history = CollectionPriceHistory(mediator)
    product_names = IdentifiedProductNames(identification.products)
    evaluator = WatchlistAlertEvaluator(
        items,
        references,
        plans,
        PlanningAppliedCoupons(mediator),
        DiscountsVerifiedCoupons(mediator),
        best_prices,
        price_history,
        product_names,
        alerts,
        clock,
    )
    evaluate = EvaluateWatchlistAlertsHandler(evaluator)
    mediator.register(AddWatchlistItem, AddWatchlistItemHandler(items, WatchlistProductResolver(mediator), clock))
    mediator.register(SetWatchlistTarget, SetWatchlistTargetHandler(items))
    mediator.register(RemoveWatchlistItem, RemoveWatchlistItemHandler(items, alerts))
    mediator.register(EvaluateWatchlistAlerts, evaluate)
    mediator.register(
        ListWatchlists,
        ListWatchlistsHandler(items, references, plans, plans, best_prices, price_history, product_names, clock),
    )
    return WatchlistAlertListener(evaluate)


def _register_monitoring(
    mediator: MediatrMediator,
    engine: Engine,
    clock: Clock,
    settings: MonitoringSettings,
    run_launcher: RunLauncher | None,
    run_listener: RunListener,
    open_purchase_lists: OpenPurchaseLists,
    stages: _Stages,
) -> None:
    runs = SqliteMonitoringRunRepository(engine)
    gate = ThreadingRunGate()
    launcher = run_launcher or ThreadedRunLauncher(lambda run_id: mediator.send(ExecuteMonitoringRun(run_id)))
    starter = MonitoringRunStarter(runs, gate, launcher, run_listener, clock)
    scope = CompositeMonitoredScope(
        SqliteWatchedProductRepository(engine),
        ReplannableSavedLists(
            PlanningSavedLists(stages.planning.list_saved_shopping_lists), stages.purchasing.list_purchase_lists
        ),
        open_purchase_lists,
    )
    mediator.register(
        TickSchedule, TickScheduleHandler(runs, starter, StaticScheduleSettings(settings.run_times), clock)
    )
    mediator.register(RunMonitoringNow, RunMonitoringNowHandler(starter, clock))
    search_texts = IdentifiedProductSearchTexts(stages.identification.products)
    mediator.register(ListSearchTexts, ListSearchTextsHandler(scope, search_texts))
    mediator.register(
        ExecuteMonitoringRun,
        ExecuteMonitoringRunHandler(
            runs,
            gate,
            scope,
            search_texts,
            CollectionOfferCollection(stages.collect_offers),
            IdentificationListingIdentification(stages.identification.identify_product),
            PlanningListReplanner(stages.planning.replan_shopping_list),
            run_listener,
            clock,
        ),
    )
    mediator.register(ListMonitoringRuns, ListMonitoringRunsHandler(runs))
