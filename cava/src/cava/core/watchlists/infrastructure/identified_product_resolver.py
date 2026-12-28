from cava.core.identification.application.commands.resolve_products import RequestedItem, ResolveProducts
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.ports.product_resolver import ResolvedProduct, UnresolvableProduct


class IdentifiedProductResolver:
    """Translates between watchlists and the identification context, which holds the rules."""

    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def resolve(
        self, ean: str | None, mpn: str | None, brand: str | None, model: str | None
    ) -> ResolvedProduct | UnresolvableProduct:
        request = ResolveProducts(((RequestedItem(ean=ean, mpn=mpn, brand=brand, model=model),),))
        match self._mediator.send(request):
            case Ok(resolved):
                line = resolved.lines[0]
                if line.rejection is not None:
                    return UnresolvableProduct(line.rejection, line.detail)
                return ResolvedProduct(line.product_ids[0], created=bool(line.created_product_ids))
            case Err(error):
                raise RuntimeError(f"cannot resolve the product: {error.message}")
