from collections.abc import Sequence

_EAN_13_LENGTH = 13


def search_text_of(
    name: str,
    *,
    brand: str | None = None,
    model: str | None = None,
    mpn: str | None = None,
    gtins: Sequence[str] = (),
) -> str:
    """The text a source is searched with for one product: brand and model, else brand and MPN, else a GTIN, else
    the name. A first guess at what finds the product; nobody has compared it with live results."""
    brand_text = _present(brand)
    if brand_text is not None and (model_text := _present(model)) is not None:
        return f"{brand_text} {model_text}"
    if brand_text is not None and (mpn_text := _present(mpn)) is not None:
        return f"{brand_text} {mpn_text}"
    if gtins:
        return _search_gtin(gtins[0])
    return name.strip()


def _present(text: str | None) -> str | None:
    if text is None or not text.strip():
        return None
    return text.strip()


def _search_gtin(gtin_14: str) -> str:
    # A 14-digit GTIN starting with 0 is an EAN-13 (or a padded UPC), which is how sites show it.
    if len(gtin_14) > _EAN_13_LENGTH and gtin_14.startswith("0"):
        return gtin_14[len(gtin_14) - _EAN_13_LENGTH :]
    return gtin_14
