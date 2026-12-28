from collections.abc import Iterable
from uuid import UUID, uuid4

from cava.core.monitoring.application.handlers.distinct import distinct_ids, distinct_texts
from cava.core.monitoring.application.handlers.list_search_texts_handler import ListSearchTextsHandler
from cava.core.monitoring.application.ports.monitored_scope import SavedList
from cava.core.monitoring.application.queries.list_search_texts import ListSearchTexts
from cava.core.shared_kernel.result import Ok

A, B, C, D = (uuid4() for _ in range(4))


class Scope:
    def __init__(
        self,
        watched: tuple[UUID, ...] = (),
        saved: tuple[tuple[UUID, ...], ...] = (),
        purchase: tuple[UUID, ...] = (),
    ) -> None:
        self._watched = watched
        self._saved = tuple(SavedList(uuid4(), f"Lista {n}", ids) for n, ids in enumerate(saved))
        self._purchase = purchase

    def watched_product_ids(self) -> tuple[UUID, ...]:
        return self._watched

    def saved_lists(self) -> tuple[SavedList, ...]:
        return self._saved

    def open_purchase_list_product_ids(self) -> tuple[UUID, ...]:
        return self._purchase


class Texts:
    def __init__(self, by_id: dict[UUID, str]) -> None:
        self._by_id = by_id
        self.asked: list[tuple[UUID, ...]] = []

    def texts_for(self, product_ids: Iterable[UUID]) -> tuple[str, ...]:
        ids = tuple(product_ids)
        self.asked.append(ids)
        return tuple(self._by_id[product_id] for product_id in ids)


NAMES = {A: "ryzen 7", B: "ssd 1tb", C: "RYZEN 7 ", D: "fonte 750w"}


def handle(scope: Scope) -> tuple[str, ...]:
    result = ListSearchTextsHandler(scope, Texts(NAMES)).handle(ListSearchTexts())
    assert isinstance(result, Ok)
    return result.value


def test_an_empty_scope_gives_no_texts_and_asks_for_none() -> None:
    texts = Texts(NAMES)

    result = ListSearchTextsHandler(Scope(), texts).handle(ListSearchTexts())

    assert result == Ok(())
    assert texts.asked == []


def test_watched_products_only() -> None:
    assert handle(Scope(watched=(A, B))) == ("ryzen 7", "ssd 1tb")


def test_saved_list_products_only() -> None:
    assert handle(Scope(saved=((B, D),))) == ("ssd 1tb", "fonte 750w")


def test_open_purchase_list_products_only() -> None:
    assert handle(Scope(purchase=(D,))) == ("fonte 750w",)


def test_the_union_keeps_the_order_watched_then_saved_lists_then_purchase_lists() -> None:
    assert handle(Scope(watched=(A,), saved=((B,),), purchase=(D,))) == ("ryzen 7", "ssd 1tb", "fonte 750w")


def test_a_product_in_several_places_is_asked_once() -> None:
    texts = Texts(NAMES)
    scope = Scope(watched=(A, B), saved=((B, A), (A,)), purchase=(B,))

    result = ListSearchTextsHandler(scope, texts).handle(ListSearchTexts())

    assert texts.asked == [(A, B)]
    assert result == Ok(("ryzen 7", "ssd 1tb"))


def test_texts_that_differ_only_by_case_and_outer_blanks_are_kept_once_with_the_first_spelling() -> None:
    assert handle(Scope(watched=(A, C))) == ("ryzen 7",)


def test_distinct_ids_keeps_the_first_occurrence_order() -> None:
    assert distinct_ids((B, A, B, C, A)) == (B, A, C)
    assert distinct_ids(()) == ()


def test_distinct_texts_drops_blanks_trims_and_ignores_case() -> None:
    assert distinct_texts(["  Ryzen ", "", "   ", "ryzen", "SSD", "ssd "]) == ("Ryzen", "SSD")
    assert distinct_texts([]) == ()
