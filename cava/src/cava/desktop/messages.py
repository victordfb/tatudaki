from collections.abc import Callable
from typing import Any

from cava.core.planning.application.commands.create_buy_plan import (
    InvalidShoppingList,
    MissingShippingFees,
    PlanningFailed,
)
from cava.core.planning.application.commands.replan_remaining import (
    NothingRecorded,
    NothingRemaining,
    NotToBuy,
    ReplanListNotFound,
)
from cava.core.planning.application.queries.get_plan import PlanNotFound as PlanNotFoundOnRead
from cava.core.planning.application.queries.get_plan import UnfulfillableLineView
from cava.core.planning.application.queries.read_shopping_list import UnreadableShoppingList
from cava.core.purchasing.application.commands.dismiss_purchase_list import AlreadyDismissed, PurchaseListNotFound
from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed, ListNotFound
from cava.core.purchasing.application.commands.mark_list_to_buy import ListHasNoPlan, QuoteListCannotBeBought
from cava.core.purchasing.application.commands.record_purchase import (
    LimitWarning,
    ListNotMarkedToBuy,
    OrderAlreadyRecorded,
    OrderNotFound,
    PlacedInTheFuture,
    PlanSuperseded,
)
from cava.core.purchasing.application.commands.record_purchase import PlanNotFound as PlanNotFoundOnRecord
from cava.core.purchasing.application.queries.get_purchase_status import PurchaseListNotMarked
from cava.core.shared_kernel.messaging import NoHandlerRegistered
from cava.desktop.formatting import format_date

UNEXPECTED_ERROR = "Ocorreu um erro inesperado. Veja o registro do aplicativo."
GENERIC_ERROR = "Não foi possível concluir a operação."
FIX_SETTINGS = "Corrija o arquivo de configuração e reinicie o Cava."
UNREADABLE_FILE = "Não foi possível ler o arquivo."
CLOSED_IN_TRAY = "O Cava continua em execução na bandeja"

APP_TITLE = "Cava"
TRAY_OPEN = "Abrir Cava"
TRAY_QUIT = "Sair"
SCHEDULER_FAILED = "Não foi possível iniciar o monitoramento automático. Veja o registro do aplicativo."
SCREEN_SHOPPING_LIST = "Lista de compras"
SCREEN_PLAN = "Plano de compras"
LIST_HINT = "Cole a lista: quantidade; EAN; MPN; marca; modelo; alternativas; aceita usado"
OPEN_FILE = "Abrir arquivo..."
FILE_LOADED = "Arquivo carregado: {name}"
FILE_DIALOG_TITLE = "Abrir lista de compras"
LIST_NAME = "Nome da lista"
DEADLINE = "Prazo (dd/mm/aaaa)"
INCLUDE_STALE = "Incluir ofertas antigas"
PLAN_BUTTON = "Planejar"
PLANNING = "Planejando..."
NO_PLAN_OPEN = "Nenhum plano aberto. Planeje uma lista na tela Lista de compras."
HISTORY = "Planos anteriores"
MARK_BOUGHT = "Marcar como comprado"
REPLAN_REMAINING = "Replanejar o restante"
DISMISS_LIST = "Dispensar lista"
ORDER_TITLE = "Pedido {number}: {title}"
PAY_NOW = "Pagar agora"
CASHBACK = "Cashback"
REAL_TOTAL = "Total real"
ORDER_TOTAL = "Total do pedido"
DISCOUNT = "Desconto"
AMOUNT_PAID = "Valor pago"
SHIPPING_PAID = "Frete pago (opcional)"
TRACKING = "Rastreio (opcional)"
CONFIRM = "Confirmar"
CANCEL = "Cancelar"
REASON = "Motivo"
DISMISS_TITLE = "Dispensar lista"
RECORD_TITLE = "Marcar como comprado"

_PAYMENT_NAMES = {"pix": "PIX", "card": "Cartão"}
_SHIPPING_BASIS_NAMES = {"quote": "cotado", "rule": "regra", "estimate": "estimado"}

_UNFULFILLABLE_REASONS = {
    "identifier_conflict": "os códigos da linha apontam para produtos diferentes",
    "no_usable_identifier": "nenhum código utilizável (EAN válido ou marca com MPN ou modelo)",
    "ambiguous_model": "o modelo corresponde a mais de um produto",
    "only_stale_offers": "só há ofertas desatualizadas",
    "only_undated_offers": "só há ofertas sem data de coleta",
    "no_offers": "nenhuma oferta encontrada",
    "no_valid_combination": "nenhuma combinação de compra válida",
}


def payment_name(method: str) -> str:
    return _PAYMENT_NAMES.get(method, method)


def shipping_basis_name(basis: str | None) -> str | None:
    return None if basis is None else _SHIPPING_BASIS_NAMES.get(basis, basis)


def unfulfillable_reason(line: UnfulfillableLineView) -> str:
    if line.reason == "insufficient_stock":
        units = line.available_units
        if units is None:
            return "estoque insuficiente"
        return f"estoque insuficiente (há {units} {'unidade' if units == 1 else 'unidades'})"
    return _UNFULFILLABLE_REASONS.get(line.reason, f"motivo desconhecido ({line.reason})")


def describe_warning(warning: LimitWarning) -> str:
    return (
        f"Atenção: limite por CPF já usado em {format_date(warning.latest_purchase_on)} "
        f"({warning.units_bought} de {warning.limit} unidades)"
    )


def _invalid_list(error: InvalidShoppingList) -> str:
    return "A lista é inválida: " + "; ".join(error.problems)


def _missing_fees(error: MissingShippingFees) -> str:
    groups = ", ".join(error.order_groups)
    return f"Faltam fretes para: {groups}. Preencha o arquivo shipping-settings.json."


def _unreadable_list(error: UnreadableShoppingList) -> str:
    return "Não foi possível ler a lista: " + "; ".join(error.problems)


def _constant(text: str) -> Callable[[Any], str]:
    return lambda error: text


_DESCRIBERS: dict[type, Callable[[Any], str]] = {
    InvalidShoppingList: _invalid_list,
    MissingShippingFees: _missing_fees,
    PlanningFailed: lambda error: f"Não foi possível planejar: {error.reason}",
    UnreadableShoppingList: _unreadable_list,
    PlanNotFoundOnRead: _constant("O plano não foi encontrado."),
    ReplanListNotFound: _constant("A lista não foi encontrada."),
    NotToBuy: _constant("A lista não está marcada para comprar ou foi dispensada."),
    NothingRecorded: _constant("Nenhuma compra foi registrada nesta lista; planeje novamente."),
    NothingRemaining: _constant("Todas as linhas da lista já foram compradas."),
    ListNotFound: _constant("A lista não foi encontrada."),
    QuoteListCannotBeBought: _constant("Uma lista de cotação não pode ser comprada."),
    ListHasNoPlan: _constant("A lista ainda não tem plano."),
    ListDismissed: _constant("A lista foi dispensada."),
    InvalidPurchaseRequest: _constant("Os dados informados não são válidos."),
    PlanNotFoundOnRecord: _constant("O plano não foi encontrado."),
    PlanSuperseded: _constant("Há um plano mais novo para esta lista; a tela foi atualizada."),
    OrderNotFound: _constant("O pedido não existe neste plano."),
    OrderAlreadyRecorded: _constant("Este pedido já foi registrado como comprado."),
    ListNotMarkedToBuy: _constant("A lista não está marcada para comprar."),
    PlacedInTheFuture: _constant("A data da compra não pode estar no futuro."),
    PurchaseListNotFound: _constant("A lista não está marcada para comprar."),
    AlreadyDismissed: _constant("A lista já foi dispensada."),
    PurchaseListNotMarked: _constant("A lista não está marcada para comprar."),
    NoHandlerRegistered: _constant(UNEXPECTED_ERROR),
}


def translated_error_types() -> frozenset[type]:
    return frozenset(_DESCRIBERS)


def describe_error(error: object) -> str:
    """The pt-BR text of an error; the English `message` of the error is for the log, never the screen."""
    describer = _DESCRIBERS.get(type(error))
    return GENERIC_ERROR if describer is None else describer(error)
