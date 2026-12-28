from decimal import ROUND_HALF_UP, Decimal

from cava.core.shared_kernel.money import Money, format_brl

_TENTH = Decimal("0.1")


def rounded_percent(percent: Decimal) -> Decimal:
    return percent.quantize(_TENTH, rounding=ROUND_HALF_UP)


def list_cheaper_title(name: str, percent: Decimal) -> str:
    return f"{name}: lista {str(rounded_percent(percent)).replace('.', ',')}% mais barata"


def below_target_title(name: str, price: Money) -> str:
    return f"{name}: abaixo do preço-alvo ({format_brl(price)})"


def ninety_day_low_title(name: str, price: Money) -> str:
    return f"{name}: menor preço dos últimos 90 dias ({format_brl(price)})"


def coupon_lowers_list_title(code: str, source: str, list_name: str) -> str:
    return f'Cupom {code} ({source}) baixou a lista "{list_name}"'
