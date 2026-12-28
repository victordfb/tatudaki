from cava.core.identification.application.commands.resolve_products import RequestedItem
from cava.core.identification.application.ports.product_matcher import ProductMatcher
from cava.core.identification.application.ports.product_repository import ProductRepository
from cava.core.identification.domain.item_resolution import ItemRejection, ItemResolution, RejectedItem, resolve_item
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers


def identifiers_of(item: RequestedItem) -> ProductIdentifiers:
    return ProductIdentifiers.from_texts(
        gtins=() if item.ean is None else (item.ean,), brand=item.brand, model=item.model, mpn=item.mpn
    )


def look_up_item(
    products: ProductRepository, matcher: ProductMatcher, identifiers: ProductIdentifiers
) -> ItemResolution:
    """What the item is among the known products; it never creates or changes anything."""
    same_model = (
        ()
        if identifiers.has_code or identifiers.model is None
        else tuple(product.product_id for product in products.all() if product.identifiers.model == identifiers.model)
    )
    return resolve_item(identifiers, matcher.match(identifiers), same_model)


def rejection_detail(
    products: ProductRepository, item_number: int, identifiers: ProductIdentifiers, rejected: RejectedItem
) -> str:
    described = [_describe(products, product_id) for product_id in rejected.products]
    return f"item {item_number}: {_reason_text(identifiers, rejected.reason, described)}"


def _reason_text(identifiers: ProductIdentifiers, reason: ItemRejection, products: list[str]) -> str:
    match reason:
        case ItemRejection.IDENTIFIER_CONFLICT:
            gtins = ", ".join(gtin.value for gtin in sorted(identifiers.gtins))
            mpn = "" if identifiers.mpn is None else f"{identifiers.mpn.brand.text} {identifiers.mpn.mpn.text}"
            return f"EAN {gtins} belongs to {products[0]}, but MPN {mpn} belongs to {products[1]}"
        case ItemRejection.NO_USABLE_IDENTIFIER:
            return "it needs a valid EAN, a brand with an MPN, or a brand with a model"
        case ItemRejection.AMBIGUOUS_MODEL:
            return f"the brand and model belong to {len(products)} products: {', '.join(products)}"


def _describe(products: ProductRepository, product_id: ProductId) -> str:
    product = products.get(product_id)
    return str(product_id.value) if product is None else f'"{product.name}" ({product_id.value})'
