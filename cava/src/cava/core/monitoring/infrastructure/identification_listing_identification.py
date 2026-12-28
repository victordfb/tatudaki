from cava.core.identification.application.commands.identify_product import (
    IdentifyProduct,
    ListingsIdentified,
    UnknownListings,
)
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok


class IdentificationListingIdentification:
    """Translates between monitoring and the identification context, which holds the rules."""

    def __init__(self, identify_product: RequestHandler[IdentifyProduct, ListingsIdentified, UnknownListings]) -> None:
        self._identify_product = identify_product

    def identify_all(self) -> None:
        match self._identify_product.handle(IdentifyProduct()):
            case Ok(_):
                return
            case Err(unknown):  # no listing was named, so none can be unknown
                raise RuntimeError(unknown.message)
