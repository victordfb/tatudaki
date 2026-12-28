from datetime import datetime
from typing import Never

from cava.core.identification.application.commands.identify_product import (
    IdentifyProduct,
    ListingsIdentified,
    UnknownListings,
)
from cava.core.identification.application.commands.resolve_products import (
    ProductsResolved,
    RequestedItem,
    ResolvedLine,
    ResolveProducts,
)
from cava.core.identification.application.handlers.item_lookup import identifiers_of, look_up_item, rejection_detail
from cava.core.identification.application.ports.product_matcher import ProductMatcher
from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.application.ports.product_watch import ProductWatch
from cava.core.identification.domain.item_resolution import (
    ItemResolution,
    KnownProduct,
    RejectedItem,
    UnknownProduct,
    product_name_of,
)
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok, Result


class ResolveProductsHandler:
    def __init__(
        self,
        products: ProductRepository,
        matcher: ProductMatcher,
        watch: ProductWatch,
        identify_product: RequestHandler[IdentifyProduct, ListingsIdentified, UnknownListings],
        clock: Clock,
    ) -> None:
        self._products = products
        self._matcher = matcher
        self._watch = watch
        self._identify_product = identify_product
        self._clock = clock

    def handle(self, request: ResolveProducts) -> Result[ProductsResolved, Never]:
        now = self._clock.now()
        # In order: a line finds the products that earlier ones created.
        lines = tuple(self._resolve_line(items, now) for items in request.lines)
        if any(line.created_product_ids for line in lines):
            self._identify_product.handle(IdentifyProduct())  # listings collected earlier may be of the new products
        return Ok(ProductsResolved(lines))

    def _resolve_line(self, items: tuple[RequestedItem, ...], now: datetime) -> ResolvedLine:
        requested = [identifiers_of(item) for item in items]
        ignored_codes = tuple(
            dict.fromkeys(
                code
                for item, identifiers in zip(items, requested, strict=True)
                for code in _ignored_codes_of(item, identifiers)
            )
        )
        # Every item is resolved before any product is created, so a rejected line normally creates nothing.
        resolutions = [self._resolve(identifiers) for identifiers in requested]
        for item_number, (identifiers, resolution) in enumerate(zip(requested, resolutions, strict=True), start=1):
            if isinstance(resolution, RejectedItem):
                return self._rejected_line(item_number, identifiers, resolution, (), ignored_codes)

        accepted: list[ProductId] = []
        created: list[ProductId] = []
        for item_number, (identifiers, first_resolution) in enumerate(
            zip(requested, resolutions, strict=True), start=1
        ):
            # A product created for an earlier item may have changed what this one is.
            resolution = self._resolve(identifiers) if created else first_resolution
            if isinstance(resolution, UnknownProduct):
                product = Product(ProductId.new(), product_name_of(identifiers), identifiers)
                resolution = self._add(product)
                if resolution == KnownProduct(product.product_id):
                    created.append(product.product_id)
            if isinstance(resolution, RejectedItem):
                return self._rejected_line(item_number, identifiers, resolution, tuple(created), ignored_codes)
            accepted.append(resolution.product_id)

        product_ids = tuple(dict.fromkeys(accepted))
        self._watch.watch(product_ids, now)
        return ResolvedLine(
            product_ids=tuple(product_id.value for product_id in product_ids),
            created_product_ids=tuple(product_id.value for product_id in created),
            ignored_codes=ignored_codes,
        )

    def _resolve(self, identifiers: ProductIdentifiers) -> ItemResolution:
        return look_up_item(self._products, self._matcher, identifiers)

    def _add(self, product: Product) -> KnownProduct | RejectedItem:
        match self._products.add(product):
            case Ok():
                return KnownProduct(product.product_id)
            case Err(taken):
                # Another thread added the code since the item was resolved, so now it has an owner.
                resolution = self._resolve(product.identifiers)
                if isinstance(resolution, UnknownProduct):
                    raise RuntimeError(f"{taken.message}, but no product matches it")
                return resolution

    def _rejected_line(
        self,
        item_number: int,
        identifiers: ProductIdentifiers,
        rejected: RejectedItem,
        created: tuple[ProductId, ...],
        ignored_codes: tuple[str, ...],
    ) -> ResolvedLine:
        return ResolvedLine(
            created_product_ids=tuple(product_id.value for product_id in created),
            rejection=rejected.reason.value,
            detail=rejection_detail(self._products, item_number, identifiers, rejected),
            ignored_codes=ignored_codes,
        )


def _ignored_codes_of(item: RequestedItem, identifiers: ProductIdentifiers) -> tuple[str, ...]:
    ean = None if identifiers.gtins else item.ean
    mpn = None if identifiers.mpn is not None else item.mpn
    return tuple(code.strip() for code in (ean, mpn) if code is not None and code.strip())
