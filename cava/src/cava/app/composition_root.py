from collections.abc import Iterable
from typing import NoReturn

from sqlalchemy import Engine

from cava.app.mediation import MediatrMediator
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.application.commands.quote_basket_shipping import QuoteBasketShipping
from cava.core.collection.application.handlers.collect_offers_handler import CollectOffersHandler
from cava.core.collection.application.handlers.list_sources_health_handler import ListSourcesHealthHandler
from cava.core.collection.application.handlers.quote_basket_shipping_handler import QuoteBasketShippingHandler
from cava.core.collection.application.ports.source_connectors import SourceConnectors
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.collection.domain.shipping import Cep
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.playwright_source_connectors import PlaywrightSourceConnectors
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KABUM, KabumConnector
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
from cava.core.discounts.application.handlers.add_cashback_rule_handler import AddCashbackRuleHandler
from cava.core.discounts.application.handlers.add_coupon_handler import AddCouponHandler
from cava.core.discounts.application.handlers.collect_coupons_handler import CollectCouponsHandler
from cava.core.discounts.application.handlers.list_cashback_rules_handler import ListCashbackRulesHandler
from cava.core.discounts.application.handlers.list_coupons_handler import ListCouponsHandler
from cava.core.discounts.application.handlers.mark_coupon_failed_handler import MarkCouponFailedHandler
from cava.core.discounts.application.handlers.refresh_cashback_rules_handler import RefreshCashbackRulesHandler
from cava.core.discounts.application.handlers.set_cashback_enabled_handler import SetCashbackEnabledHandler
from cava.core.discounts.application.handlers.verify_coupon_handler import VerifyCouponHandler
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
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan
from cava.core.planning.application.handlers.coverage_report_handler import CoverageReportHandler
from cava.core.planning.application.handlers.create_buy_plan_handler import CreateBuyPlanHandler
from cava.core.planning.application.handlers.get_plan_handler import GetPlanHandler
from cava.core.planning.application.handlers.list_plans_handler import ListPlansHandler
from cava.core.planning.application.handlers.read_shopping_list_handler import ReadShoppingListHandler
from cava.core.planning.application.ports.cashback_catalog import CashbackCatalog
from cava.core.planning.application.ports.coupon_catalog import CouponCatalog
from cava.core.planning.application.ports.coverage_sources import CoverageSources
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.ports.product_lookup import ProductLookup
from cava.core.planning.application.ports.product_resolver import ProductResolver
from cava.core.planning.application.ports.shipping_quoter import ShippingQuoter
from cava.core.planning.application.queries.coverage_report import CoverageReport
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.application.queries.read_shopping_list import ReadShoppingList
from cava.core.planning.domain.coupon import CouponPriceBaseRule
from cava.core.planning.domain.source_shipping import SourceShippingEstimate, SourceShippingRate
from cava.core.planning.infrastructure.collected_offer_catalog import CollectedOfferCatalog
from cava.core.planning.infrastructure.collected_shipping_quoter import CollectedShippingQuoter
from cava.core.planning.infrastructure.csv_shopping_list_reader import CsvShoppingListReader
from cava.core.planning.infrastructure.discounts_cashback_catalog import DiscountsCashbackCatalog
from cava.core.planning.infrastructure.identified_product_lookup import IdentifiedProductLookup
from cava.core.planning.infrastructure.identified_product_resolver import IdentifiedProductResolver
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import (
    SqliteShoppingListRepository,
)
from cava.core.planning.infrastructure.solver.highs_plan_solver import HighsPlanSolver
from cava.core.planning.infrastructure.source_names import RegisteredSourceNames
from cava.core.planning.infrastructure.stored_coupon_catalog import StoredCouponCatalog
from cava.core.shared_kernel.business_calendar import BusinessCalendar
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.messaging import Mediator

_NO_PORTALS = InMemoryCashbackProviders({})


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
) -> Mediator:
    mediator = MediatrMediator()
    # Each bounded context registers its handlers here as it arrives.
    resolve_products, find_products = _register_product_identification(
        mediator, engine, clock, text_match_policy or TextMatchPolicy()
    )
    _register_buy_planning(
        mediator,
        engine,
        clock,
        offer_catalog,
        coupon_catalog,
        cashback_catalog,
        IdentifiedProductResolver(resolve_products),
        shipping_quoter,
        IdentifiedProductLookup(find_products),
        RegisteredSourceNames(source_connectors),
    )
    _register_offer_collection(mediator, engine, clock, source_connectors)
    _register_discounts(mediator, engine, clock, coupon_providers or _NoCouponProviders())
    _register_cashback_rules(mediator, engine, clock, source_connectors, cashback_providers or _NO_PORTALS)
    return mediator


def build_source_connectors(settings: BrowserSettings, clock: Clock) -> SourceConnectors:
    """Build it once and keep it while the app is open: it holds each source's wait between pages."""
    connectors = {
        KABUM: KabumConnector,
        PICHAU: PichauConnector,
        TERABYTE: TerabyteConnector,
        MERCADO_LIVRE: MercadoLivreConnector,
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
) -> OfferCatalog:
    """Plans from collected data; a plan that could buy at a source without shipping information is refused."""
    return CollectedOfferCatalog(
        SqliteListingRepository(engine),
        SqliteSourceHealthRepository(engine),
        SqliteReviewItemRepository(engine),
        sources,
        shipping_rates,
        shipping_estimates,
        BusinessCalendar(),
    )


def build_shipping_quoter(
    engine: Engine, source_connectors: SourceConnectors, workshop_cep: Cep, clock: Clock
) -> ShippingQuoter:
    """Plans quote the baskets they choose from the sites' calculators, always for the workshop CEP (BR-BP-36)."""
    quotes = QuoteBasketShippingHandler(source_connectors, SqliteShippingQuoteRepository(engine), clock)
    return CollectedShippingQuoter(SqliteListingRepository(engine), quotes, source_connectors.sources(), workshop_cep)


def build_stored_coupon_catalog(engine: Engine, price_bases: Iterable[CouponPriceBaseRule] = ()) -> CouponCatalog:
    """Plans with the coupons people entered; `AddCoupon`, `VerifyCoupon` and `MarkCouponFailed` change them."""
    return StoredCouponCatalog(SqliteCouponRepository(engine), price_bases)


def _register_discounts(
    mediator: MediatrMediator, engine: Engine, clock: Clock, coupon_providers: CouponProviders
) -> None:
    coupons = SqliteCouponRepository(engine)
    mediator.register(CollectCoupons, CollectCouponsHandler(coupon_providers, coupons, clock))
    mediator.register(AddCoupon, AddCouponHandler(coupons, clock))
    mediator.register(VerifyCoupon, VerifyCouponHandler(coupons, clock))
    mediator.register(MarkCouponFailed, MarkCouponFailedHandler(coupons, clock))
    mediator.register(ListCoupons, ListCouponsHandler(coupons, clock))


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
) -> None:
    shopping_lists = SqliteShoppingListRepository(engine)
    buy_plans = SqliteBuyPlanRepository(engine)
    mediator.register(
        CreateBuyPlan,
        CreateBuyPlanHandler(
            shopping_lists,
            buy_plans,
            offer_catalog,
            coupon_catalog,
            cashback_catalog,
            HighsPlanSolver(),
            product_resolver,
            clock,
            shipping_quoter,
        ),
    )
    mediator.register(ListPlans, ListPlansHandler(buy_plans, shopping_lists))
    mediator.register(GetPlan, GetPlanHandler(buy_plans, shopping_lists))
    mediator.register(ReadShoppingList, ReadShoppingListHandler(CsvShoppingListReader()))
    mediator.register(
        CoverageReport,
        CoverageReportHandler(CsvShoppingListReader(), product_lookup, offer_catalog, coverage_sources, clock),
    )


def _register_offer_collection(
    mediator: MediatrMediator, engine: Engine, clock: Clock, source_connectors: SourceConnectors
) -> None:
    runs = SqliteCollectionRunRepository(engine)
    source_health = SqliteSourceHealthRepository(engine)
    mediator.register(
        CollectOffers,
        CollectOffersHandler(source_connectors, SqliteListingRepository(engine), runs, source_health, clock),
    )
    mediator.register(ListSourcesHealth, ListSourcesHealthHandler(source_connectors, source_health, runs))
    mediator.register(
        QuoteBasketShipping,
        QuoteBasketShippingHandler(source_connectors, SqliteShippingQuoteRepository(engine), clock),
    )


def _register_product_identification(
    mediator: MediatrMediator, engine: Engine, clock: Clock, text_match_policy: TextMatchPolicy
) -> tuple[ResolveProductsHandler, FindProductsHandler]:
    """Also returns the handlers that buy planning resolves and looks up its lines with."""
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
    return resolve_products, find_products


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
