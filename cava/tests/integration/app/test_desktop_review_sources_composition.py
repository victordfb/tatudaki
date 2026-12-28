"""The review and sources view models over the real mediator and a SQLite database, with a scripted source."""

from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.alerts.application.commands.reconcile_connector_alerts import ReconcileConnectorAlerts
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.infrastructure.persistence.sqlite_product_repository import SqliteProductRepository
from cava.core.monitoring.application.queries.list_search_texts import ListSearchTexts
from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.cashback_model import CashbackForm
from cava.desktop.cashback_view_model import CashbackViewModel
from cava.desktop.coupons_model import CouponForm
from cava.desktop.coupons_view_model import CouponsViewModel
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.review_queue_view_model import ReviewQueueViewModel
from cava.desktop.sources_view_model import SourcesViewModel

MERCADO_LIVRE = Source(SourceId("mercado-livre"), "Mercado Livre")
PRODUCT_NAME = "WD Black SN770 1TB"
LISTING_TITLE = "WD Black SN770 2TB NVMe"
NOW = datetime(2026, 12, 28, 8, 0, tzinfo=BUSINESS_TIME_ZONE)


class Stack:
    def __init__(self, database_file: Path) -> None:
        self.clock = FakeClock(NOW)
        self.source = FakeSourceConnector()
        self.engine: Engine = create_database_engine(database_file)
        upgrade_database(self.engine)
        self.product = Product(ProductId.new(), PRODUCT_NAME)
        assert SqliteProductRepository(self.engine).add(self.product) == Ok(None)
        SqliteWatchedProductRepository(self.engine).watch(WatchedProduct(self.product.product_id.value, NOW))
        self.mediator: Mediator = build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=InMemoryOfferCatalog((), ()),
            coupon_catalog=InMemoryCouponCatalog(),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors({MERCADO_LIVRE: self.source}),
        )
        dispatcher = ImmediateDispatcher()
        self.sources = SourcesViewModel(self.mediator, dispatcher)
        self.review = ReviewQueueViewModel(self.mediator, dispatcher)
        self.coupons = CouponsViewModel(self.mediator, dispatcher, "victor")
        self.cashback = CashbackViewModel(self.mediator, dispatcher)

    def shows_a_listing(self) -> None:
        listing = ObservedListing(
            source_id=MERCADO_LIVRE.source_id,
            external_id="MLB123",
            seller=Seller("77", "Loja A"),
            url="https://mercado-livre.example/MLB123",
            title=LISTING_TITLE,
            condition=Condition.NEW,
            card_price=Money.of("499.90"),
            pix_price=None,
            stock=None,
            seen_at=self.clock.now(),
        )
        self.source.answer_search(PRODUCT_NAME, Ok((listing,)))

    def asks_for_a_human(self) -> None:
        self.source.answer_search(PRODUCT_NAME, Err(ConnectorFailure(FailureKind.HUMAN_CHECK, "a human check")))

    def run_now(self) -> str:
        self.clock.advance(timedelta(hours=1))
        self.sources.run_now(MERCADO_LIVRE.source_id.value)
        return self.sources.row_message(MERCADO_LIVRE.source_id.value) or ""


@pytest.fixture
def stack(tmp_path: Path) -> Iterator[Stack]:
    stack = Stack(tmp_path / "cava.db")
    yield stack
    stack.engine.dispose()


def test_the_search_texts_are_what_the_monitor_searches_with(stack: Stack) -> None:
    assert stack.mediator.send(ListSearchTexts()) == Ok((PRODUCT_NAME,))


def test_every_request_the_sources_screen_sends_has_a_handler(stack: Stack) -> None:
    assert isinstance(stack.mediator.send(ReconcileConnectorAlerts()), Ok)


def test_a_blocked_source_whose_connector_now_reads_ends_healthy_through_run_now(stack: Stack) -> None:
    stack.sources.refresh()
    stack.asks_for_a_human()

    first = stack.run_now()

    assert first == "Bloqueado: peça verificação humana"
    assert stack.sources.rows[0].health_text == "Bloqueado"
    assert stack.sources.rows[0].reason_text == "precisa de verificação humana"
    stack.shows_a_listing()

    second = stack.run_now()

    assert second.startswith("Concluída: 1 preço lido. Saudável")
    assert "identificação falhou" not in second
    assert stack.sources.rows[0].health_text == "Saudável"
    assert stack.sources.busy_source is None


def test_a_source_still_blocked_says_so_again(stack: Stack) -> None:
    stack.sources.refresh()
    stack.asks_for_a_human()
    stack.run_now()

    assert stack.run_now() == "Bloqueado: peça verificação humana de novo"


def test_a_review_item_answered_through_the_view_model_links_the_listing_and_leaves_the_queue(stack: Stack) -> None:
    stack.shows_a_listing()
    stack.run_now()
    stack.review.refresh()
    assert [row.title for row in stack.review.rows] == [LISTING_TITLE]
    row = stack.review.rows[0]
    assert row.source_name == "Mercado Livre"
    assert [candidate.name for candidate in row.candidates] == [PRODUCT_NAME]
    same = next(option for option in row.options if option.kind == "same")

    stack.review.answer(same)

    assert stack.review.rows == ()
    assert stack.review.message == f"{LISTING_TITLE} vinculado a {PRODUCT_NAME}"
    [listing] = SqliteListingRepository(stack.engine).open_listings_of(MERCADO_LIVRE.source_id)
    assert listing.product_id == str(stack.product.product_id.value)


def test_answering_ignore_closes_the_item_and_the_queue_stays_empty(stack: Stack) -> None:
    stack.shows_a_listing()
    stack.run_now()
    stack.review.refresh()
    ignore = next(option for option in stack.review.rows[0].options if option.kind == "ignore")

    stack.review.answer(ignore)
    stack.review.refresh()

    assert stack.review.rows == ()
    assert stack.review.state == "ready"


def test_an_item_answered_elsewhere_is_refused_in_pt_br_and_the_queue_is_read_again(stack: Stack) -> None:
    stack.shows_a_listing()
    stack.run_now()
    other = ReviewQueueViewModel(stack.mediator, ImmediateDispatcher())
    stack.review.refresh()
    other.refresh()
    answer_new = next(option for option in stack.review.rows[0].options if option.kind == "new")
    answer_ignore = next(option for option in other.rows[0].options if option.kind == "ignore")
    stack.review.answer(answer_new)

    other.answer(answer_ignore)

    assert other.message == "O item já foi respondido; a fila foi atualizada."
    assert other.rows == ()


def test_a_coupon_added_by_hand_on_a_registered_source_is_stored_and_verified(stack: Stack) -> None:
    stack.coupons.refresh()
    assert stack.coupons.sources == ("Mercado Livre",)

    stack.coupons.add(
        CouponForm(source="Mercado Livre", code="verao10", value="10", cap="50,00", expires_on="31/12/2030")
    )

    assert stack.coupons.error is None
    [row] = stack.coupons.rows
    assert (row.source, row.discount, row.verification) == ("Mercado Livre", "10% (teto R$ 50,00)", "Não verificado")
    stack.coupons.verify(row.coupon_id)
    assert stack.coupons.error is None
    assert stack.coupons.rows[0].verification.startswith("Verificado até")


def test_a_second_equal_coupon_is_refused_in_pt_br(stack: Stack) -> None:
    form = CouponForm(source="Mercado Livre", code="verao10", value="10", expires_on="31/12/2030")
    stack.coupons.add(form)

    stack.coupons.add(form)

    assert stack.coupons.error == "Já existe um cupom igual, ainda válido."


def test_a_cashback_rule_added_by_hand_is_listed_and_the_provider_can_be_switched_off(stack: Stack) -> None:
    stack.cashback.add(CashbackForm(source="Mercado Livre", provider="Méliuz", percent="3,5", cap="40,00"))

    assert stack.cashback.error is None
    assert stack.cashback.message == "Regra adicionada (versão 1)."
    [row] = stack.cashback.rows
    assert (row.label, row.status, row.terms) == ("Mercado Livre / Méliuz", "Ativo", "3,5% (teto R$ 40,00)")

    stack.cashback.set_enabled("Méliuz", False)

    assert stack.cashback.rows[0].status == "Desligado"
    stack.cashback.add(CashbackForm(source="Mercado Livre", provider="Méliuz", percent="3,5", cap="40,00"))
    assert stack.cashback.message == "Nada mudou: os termos já eram estes."
    stack.cashback.add(CashbackForm(source="Mercado Livre", provider="Méliuz", percent="4"))
    assert stack.cashback.message == "Regra alterada: nova versão 2."


def test_a_cashback_rule_for_an_unknown_source_is_refused_in_pt_br(stack: Stack) -> None:
    stack.cashback.add(CashbackForm(source="Loja X", provider="Méliuz", percent="3,5"))

    assert stack.cashback.error == "A fonte Loja X não é conhecida."


def test_switching_an_unknown_provider_is_refused_in_pt_br(stack: Stack) -> None:
    stack.cashback.set_enabled("Ninguém", False)

    assert stack.cashback.error == "Ninguém não tem regra de cashback."
