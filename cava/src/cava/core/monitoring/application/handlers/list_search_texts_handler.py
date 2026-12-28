from typing import Never

from cava.core.monitoring.application.handlers.distinct import distinct_ids, distinct_texts
from cava.core.monitoring.application.ports.monitored_scope import MonitoredScope
from cava.core.monitoring.application.ports.product_search_texts import ProductSearchTexts
from cava.core.monitoring.application.queries.list_search_texts import ListSearchTexts
from cava.core.shared_kernel.result import Ok, Result


class ListSearchTextsHandler:
    def __init__(self, scope: MonitoredScope, search_texts: ProductSearchTexts) -> None:
        self._scope = scope
        self._search_texts = search_texts

    def handle(self, request: ListSearchTexts) -> Result[tuple[str, ...], Never]:
        product_ids = distinct_ids(
            (
                *self._scope.watched_product_ids(),
                *(product_id for saved in self._scope.saved_lists() for product_id in saved.product_ids),
                *self._scope.open_purchase_list_product_ids(),
            )
        )
        if not product_ids:
            return Ok(())
        return Ok(distinct_texts(self._search_texts.texts_for(product_ids)))
