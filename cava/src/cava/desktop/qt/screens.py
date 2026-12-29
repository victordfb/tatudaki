from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtWidgets import QWidget

from cava.core.planning.application.queries.get_plan import BuyPlanView
from cava.desktop.browser_setup_view_model import BrowserSetupViewModel
from cava.desktop.cashback_view_model import CashbackViewModel
from cava.desktop.coupons_view_model import CouponsViewModel
from cava.desktop.dispatcher import Dispatcher
from cava.desktop.messages import (
    SCREEN_PLAN,
    SCREEN_REVIEW,
    SCREEN_SETTINGS,
    SCREEN_SHOPPING_LIST,
    SCREEN_SOURCES,
)
from cava.desktop.plan_view_model import PlanViewModel
from cava.desktop.qt.plan_widget import PlanWidget
from cava.desktop.qt.review_widget import ReviewWidget
from cava.desktop.qt.settings_widget import SettingsWidget
from cava.desktop.qt.shopping_list_widget import ShoppingListWidget
from cava.desktop.qt.sources_widget import SourcesWidget
from cava.desktop.review_queue_view_model import ReviewQueueViewModel
from cava.desktop.runtime import DesktopRuntime
from cava.desktop.settings_view_model import SettingsViewModel
from cava.desktop.shopping_list_view_model import ShoppingListViewModel
from cava.desktop.sources_view_model import SourcesViewModel

SHOPPING_LIST_ID = "shopping-list"
PLAN_ID = "plan"
SETTINGS_ID = "settings"
REVIEW_ID = "review-queue"
SOURCES_ID = "sources"


@dataclass
class ScreenContext:
    """What every screen shares; screens of #36 and #37 take their own view models from `runtime` and `dispatcher`."""

    runtime: DesktopRuntime
    dispatcher: Dispatcher
    navigate: Callable[[str], None] = field(default=lambda screen_id: None)
    shopping_list: ShoppingListViewModel = field(init=False)
    plan: PlanViewModel = field(init=False)
    settings: SettingsViewModel | None = field(init=False, default=None)
    _shown_plan: BuyPlanView | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        runtime = self.runtime
        self.shopping_list = ShoppingListViewModel(
            runtime.mediator, self.dispatcher, runtime.clock, runtime.planning_enabled, runtime.workshop_cep_missing
        )
        self.plan = PlanViewModel(runtime.mediator, self.dispatcher, runtime.operator)
        self.shopping_list.add_listener(self._planned)
        if runtime.settings is not None:
            browser = None if runtime.browser is None else BrowserSetupViewModel(runtime.browser, self.dispatcher)
            self.settings = SettingsViewModel(runtime.settings, self.dispatcher, browser)

    def _planned(self) -> None:
        view = self.shopping_list.plan_view
        if self.shopping_list.state == "plan_ready" and view is not None and view is not self._shown_plan:
            self._shown_plan = view
            self.plan.show(view, lambda: self.navigate(PLAN_ID))


@dataclass(frozen=True, slots=True)
class Screen:
    id: str
    title: str
    create: Callable[[ScreenContext], QWidget]


def _settings_widget(context: ScreenContext) -> QWidget:
    assert context.settings is not None
    widget = SettingsWidget(context.settings)
    context.settings.load()
    return widget


def _review_screen(context: ScreenContext) -> QWidget:
    return ReviewWidget(ReviewQueueViewModel(context.runtime.mediator, context.dispatcher))


def _sources_screen(context: ScreenContext) -> QWidget:
    runtime = context.runtime
    return SourcesWidget(
        SourcesViewModel(runtime.mediator, context.dispatcher, runtime.browser_launcher),
        CouponsViewModel(runtime.mediator, context.dispatcher, runtime.operator),
        CashbackViewModel(runtime.mediator, context.dispatcher),
    )


def default_screens(include_settings: bool = False) -> tuple[Screen, ...]:
    screens = (
        Screen(
            SHOPPING_LIST_ID,
            SCREEN_SHOPPING_LIST,
            lambda context: ShoppingListWidget(
                context.shopping_list, on_open_settings=lambda: context.navigate(SETTINGS_ID)
            ),
        ),
        Screen(PLAN_ID, SCREEN_PLAN, lambda context: PlanWidget(context.plan)),
        Screen(REVIEW_ID, SCREEN_REVIEW, _review_screen),
        Screen(SOURCES_ID, SCREEN_SOURCES, _sources_screen),
    )
    if not include_settings:
        return screens
    return (*screens, Screen(SETTINGS_ID, SCREEN_SETTINGS, _settings_widget))
