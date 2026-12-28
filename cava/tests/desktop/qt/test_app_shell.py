import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QLabel, QSystemTrayIcon

from cava.core.monitoring.application.commands.tick_schedule import TickSchedule
from cava.core.monitoring.infrastructure.in_app_scheduler import InAppScheduler
from cava.desktop.messages import (
    APP_TITLE,
    SCHEDULER_FAILED,
    SCREEN_PLAN,
    SCREEN_REVIEW,
    SCREEN_SHOPPING_LIST,
    SCREEN_SOURCES,
    TRAY_OPEN,
    TRAY_QUIT,
)
from cava.desktop.qt.screens import PLAN_ID, REVIEW_ID, SHOPPING_LIST_ID, SOURCES_ID, Screen, default_screens
from cava.desktop.qt.tray import make_icon, tray_available
from tests.desktop_world import a_clock
from tests.qt_world import ControlledWaiter, FakeScheduler, TickRecordingMediator, a_runtime, pump

type ShellFactory = Callable[..., Any]


def started_shell(make_shell: ShellFactory, with_tray: bool, scheduler: FakeScheduler | None = None) -> Any:
    fake = FakeScheduler() if scheduler is None else scheduler
    shell = make_shell(a_runtime(scheduler=fake), with_tray=with_tray)
    shell.start()
    return shell


def test_closing_the_window_hides_it_and_keeps_the_app_and_the_scheduler(
    qapp: QApplication, make_shell: ShellFactory
) -> None:
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=True, scheduler=scheduler)
    closed: list[bool] = []
    shell.window.closed_to_tray.connect(lambda: closed.append(True))
    assert shell.window.isVisible()

    accepted = shell.window.close()

    assert accepted is False
    assert not shell.window.isVisible()
    assert QApplication.instance() is qapp
    assert not qapp.closingDown()
    assert scheduler.stops == 0
    assert closed == [True]


def test_the_application_does_not_quit_when_the_last_window_closes(
    qapp: QApplication, make_shell: ShellFactory
) -> None:
    make_shell(a_runtime(), with_tray=True)

    assert qapp.quitOnLastWindowClosed() is False


def test_the_tray_tells_about_the_tray_only_the_first_time_per_run(
    make_shell: ShellFactory, tray_calls: dict[str, int]
) -> None:
    shell = started_shell(make_shell, with_tray=True)

    shell.window.close()
    shell.open_window()
    shell.window.close()

    assert tray_calls["notify"] == 1


def test_the_tray_menu_has_exactly_abrir_cava_and_sair(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime(), with_tray=True)

    assert [action.text() for action in shell.tray.menu.actions()] == ["Abrir Cava", "Sair"]
    assert (TRAY_OPEN, TRAY_QUIT) == ("Abrir Cava", "Sair")


def test_abrir_cava_shows_the_hidden_window(make_shell: ShellFactory) -> None:
    shell = started_shell(make_shell, with_tray=True)
    shell.window.close()
    assert not shell.window.isVisible()

    shell.tray.open_action.trigger()

    assert shell.window.isVisible()


@pytest.mark.parametrize(
    "reason", [QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick]
)
def test_a_click_or_double_click_on_the_icon_shows_the_window(make_shell: ShellFactory, reason: Any) -> None:
    shell = started_shell(make_shell, with_tray=True)
    shell.window.close()

    shell.tray.icon.activated.emit(reason)

    assert shell.window.isVisible()


@pytest.mark.parametrize(
    "reason", [QSystemTrayIcon.ActivationReason.Context, QSystemTrayIcon.ActivationReason.MiddleClick]
)
def test_other_activations_of_the_icon_leave_the_window_hidden(make_shell: ShellFactory, reason: Any) -> None:
    shell = started_shell(make_shell, with_tray=True)
    shell.window.close()

    shell.tray.icon.activated.emit(reason)

    assert not shell.window.isVisible()


def test_the_tray_was_asked_to_show_when_the_app_starts(make_shell: ShellFactory, tray_calls: dict[str, int]) -> None:
    started_shell(make_shell, with_tray=True)

    assert tray_calls["show"] == 1


def test_without_a_tray_closing_minimizes_the_window_instead_of_hiding_it(make_shell: ShellFactory) -> None:
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=False, scheduler=scheduler)
    assert shell.tray is None

    accepted = shell.window.close()

    assert accepted is False
    assert shell.window.isMinimized()
    assert scheduler.stops == 0


def test_without_a_tray_the_minimized_window_can_be_brought_back(make_shell: ShellFactory) -> None:
    shell = started_shell(make_shell, with_tray=False)
    shell.window.close()

    shell.open_window()

    assert not shell.window.isMinimized()
    assert shell.window.isVisible()


def test_the_window_closes_for_real_once_exit_is_allowed(make_shell: ShellFactory) -> None:
    shell = started_shell(make_shell, with_tray=False)
    shell.window.allow_exit()

    assert shell.window.close() is True
    assert not shell.window.isVisible()


def test_start_starts_the_scheduler_once_and_a_second_start_does_nothing(make_shell: ShellFactory) -> None:
    scheduler = FakeScheduler()
    shell = make_shell(a_runtime(scheduler=scheduler), with_tray=False)

    shell.start()
    shell.start()

    assert scheduler.starts == 1


def test_start_without_showing_the_window_still_starts_the_scheduler(make_shell: ShellFactory) -> None:
    scheduler = FakeScheduler()
    shell = make_shell(a_runtime(scheduler=scheduler), with_tray=True)

    shell.start(show_window=False)

    assert scheduler.starts == 1
    assert not shell.window.isVisible()


def test_quit_stops_the_scheduler_exactly_once_even_when_called_twice(
    qapp: QApplication, make_shell: ShellFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    quits: list[bool] = []
    monkeypatch.setattr(qapp, "quit", lambda: quits.append(True))
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=False, scheduler=scheduler)

    shell.quit()
    shell.quit()

    assert scheduler.stops == 1
    assert quits == [True, True]
    assert shell.window.close() is True


def test_the_sair_action_stops_the_scheduler_once_and_quits(
    qapp: QApplication, make_shell: ShellFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    quits: list[bool] = []
    monkeypatch.setattr(qapp, "quit", lambda: quits.append(True))
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=True, scheduler=scheduler)

    shell.tray.quit_action.trigger()
    shell.tray.quit_action.trigger()

    assert scheduler.stops == 1
    assert quits[0] is True


def test_the_session_ending_stops_the_scheduler_once(qapp: QApplication, make_shell: ShellFactory) -> None:
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=False, scheduler=scheduler)

    qapp.aboutToQuit.emit()
    shell.quit()

    assert scheduler.stops == 1


def test_a_scheduler_that_fails_to_start_shows_a_banner_and_the_window_still_opens(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime(scheduler=FakeScheduler(fail_on_start=True)), with_tray=False)

    shell.start()

    assert SCHEDULER_FAILED in shell.window.banner.text()
    assert not shell.window.banner.isHidden()
    assert shell.window.isVisible()


def test_a_scheduler_that_fails_to_stop_does_not_stop_the_quit(
    qapp: QApplication, make_shell: ShellFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken(FakeScheduler):
        def stop(self) -> None:
            super().stop()
            raise RuntimeError("cannot stop")

    monkeypatch.setattr(qapp, "quit", lambda: None)
    scheduler = Broken()
    shell = started_shell(make_shell, with_tray=False, scheduler=scheduler)

    shell.quit()

    assert scheduler.stops == 1
    assert shell.window.close() is True


def test_settings_problems_are_shown_in_a_banner(make_shell: ShellFactory) -> None:
    problem = "shipping-settings.json não encontrado em C:/dados"
    shell = make_shell(a_runtime(settings_problems=(problem, "outro problema")), with_tray=False)

    assert not shell.window.banner.isHidden()
    assert problem in shell.window.banner.text()
    assert "outro problema" in shell.window.banner.text()


def test_there_is_no_banner_without_settings_problems(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime(), with_tray=False)

    assert shell.window.banner.isHidden()


def test_the_window_has_the_four_screens_in_a_sidebar_and_starts_on_the_list(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime(), with_tray=False)
    window = shell.window

    assert window.windowTitle() == APP_TITLE
    assert [window.sidebar.item(row).text() for row in range(window.sidebar.count())] == [
        SCREEN_SHOPPING_LIST,
        SCREEN_PLAN,
        SCREEN_REVIEW,
        SCREEN_SOURCES,
    ]
    assert window.current_screen_id() == SHOPPING_LIST_ID
    window.sidebar.setCurrentRow(1)
    assert window.current_screen_id() == PLAN_ID


def test_default_screens_are_the_list_the_plan_the_review_queue_and_the_sources() -> None:
    assert [(screen.id, screen.title) for screen in default_screens()] == [
        (SHOPPING_LIST_ID, SCREEN_SHOPPING_LIST),
        (PLAN_ID, SCREEN_PLAN),
        (REVIEW_ID, SCREEN_REVIEW),
        (SOURCES_ID, SCREEN_SOURCES),
    ]


def test_a_screen_can_be_plugged_into_the_window(qapp: QApplication, make_shell: ShellFactory) -> None:
    from cava.desktop.dispatcher import ImmediateDispatcher
    from cava.desktop.qt.main_window import MainWindow
    from cava.desktop.qt.screens import ScreenContext

    context = ScreenContext(a_runtime(), ImmediateDispatcher())
    extra = Screen("extra", "Extra", lambda _context: QLabel("extra"))
    screens = (*default_screens(), extra)

    window = MainWindow(screens, context, tray_available=False)
    window.show_screen("extra")

    assert window.sidebar.count() == len(screens) == len(default_screens()) + 1
    assert window.current_screen_id() == "extra"
    window.allow_exit()
    window.close()


def test_the_icon_is_drawn_without_a_resource_file() -> None:
    icon = make_icon()

    assert not icon.isNull()
    assert not icon.pixmap(32, 32).isNull()


def test_tray_availability_is_a_boolean() -> None:
    assert isinstance(tray_available(), bool)


def test_the_scheduler_keeps_ticking_with_the_window_closed_and_stops_only_on_sair(
    qapp: QApplication, make_shell: ShellFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(qapp, "quit", lambda: None)
    clock = a_clock()
    mediator = TickRecordingMediator()
    waiter = ControlledWaiter()
    scheduler = InAppScheduler(mediator, clock, waiter)
    runtime = a_runtime(mediator=mediator, scheduler=scheduler)
    shell = make_shell(runtime, with_tray=True)

    shell.start()
    assert mediator.sent == [TickSchedule(starting=True)]
    shell.window.close()
    assert not shell.window.isVisible()
    clock.advance(timedelta(hours=5))
    waiter.release_tick()

    assert mediator.wait_for(2)
    assert mediator.sent[1] == TickSchedule()
    assert "monitoring-scheduler" in {thread.name for thread in threading.enumerate() if thread.is_alive()}
    waiter.release_tick()
    assert mediator.wait_for(3)

    shell.tray.quit_action.trigger()

    assert "monitoring-scheduler" not in {thread.name for thread in threading.enumerate() if thread.is_alive()}
    count = len(mediator.sent)
    waiter.release_tick()
    pump(qapp, lambda: False, seconds=0.05)
    assert len(mediator.sent) == count


def test_the_session_ending_allows_the_window_to_close_and_stops_the_scheduler_once(
    qapp: QApplication, make_shell: ShellFactory
) -> None:
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=True, scheduler=scheduler)

    shell.session_ending()

    assert scheduler.stops == 1
    assert shell.window.close() is True


def test_the_session_ending_accepts_the_session_manager_argument_without_creating_one(
    make_shell: ShellFactory,
) -> None:
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=False, scheduler=scheduler)

    shell.session_ending(object())

    assert scheduler.stops == 1


def test_a_second_session_ending_and_the_later_quit_do_not_stop_the_scheduler_again(
    qapp: QApplication, make_shell: ShellFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(qapp, "quit", lambda: None)
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=True, scheduler=scheduler)

    shell.session_ending()
    shell.session_ending()
    shell.quit()
    qapp.aboutToQuit.emit()

    assert scheduler.stops == 1


def test_the_session_ending_before_the_scheduler_started_stops_nothing(make_shell: ShellFactory) -> None:
    scheduler = FakeScheduler()
    shell = make_shell(a_runtime(scheduler=scheduler), with_tray=False)

    shell.session_ending()

    assert scheduler.stops == 0
    assert shell.window.close() is True


def test_a_scheduler_that_fails_to_stop_does_not_stop_the_session_from_ending(make_shell: ShellFactory) -> None:
    class Broken(FakeScheduler):
        def stop(self) -> None:
            super().stop()
            raise RuntimeError("cannot stop")

    scheduler = Broken()
    shell = started_shell(make_shell, with_tray=False, scheduler=scheduler)

    shell.session_ending()

    assert scheduler.stops == 1
    assert shell.window.close() is True


def test_the_session_manager_signal_is_connected_to_the_shell(qapp: QApplication, make_shell: ShellFactory) -> None:
    signature = "2commitDataRequest(QSessionManager&)"
    before = qapp.receivers(signature)

    make_shell(a_runtime(), with_tray=False)

    assert qapp.receivers(signature) == before + 1


@pytest.fixture
def plain_window(qapp: QApplication) -> Any:
    from cava.desktop.dispatcher import ImmediateDispatcher
    from cava.desktop.qt.main_window import MainWindow
    from cava.desktop.qt.screens import ScreenContext

    windows: list[MainWindow] = []

    def build(tray_available: bool, on_quit: Callable[[], None] | None) -> MainWindow:
        context = ScreenContext(a_runtime(), ImmediateDispatcher())
        window = MainWindow(default_screens(), context, tray_available=tray_available, on_quit=on_quit)
        windows.append(window)
        return window

    yield build
    for window in windows:
        window.allow_exit()
        window.close()
        window.deleteLater()
    qapp.processEvents()


def test_without_a_tray_and_with_on_quit_there_is_a_sair_button_that_calls_it(plain_window: Any) -> None:
    quits: list[bool] = []
    window = plain_window(False, lambda: quits.append(True))

    assert window.quit_button is not None
    assert window.quit_button.text() == TRAY_QUIT
    window.quit_button.click()

    assert quits == [True]


def test_with_a_tray_there_is_no_sair_button(plain_window: Any) -> None:
    assert plain_window(True, lambda: None).quit_button is None


def test_without_on_quit_there_is_no_sair_button_even_without_a_tray(plain_window: Any) -> None:
    assert plain_window(False, None).quit_button is None


def test_the_shell_wires_the_sair_button_to_its_quit(
    qapp: QApplication, make_shell: ShellFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(qapp, "quit", lambda: None)
    scheduler = FakeScheduler()
    shell = started_shell(make_shell, with_tray=False, scheduler=scheduler)

    assert shell.window.quit_button is not None
    shell.window.quit_button.click()

    assert scheduler.stops == 1
    assert shell.window.close() is True


def test_the_shell_with_a_tray_has_no_sair_button(make_shell: ShellFactory) -> None:
    assert make_shell(a_runtime(), with_tray=True).window.quit_button is None


def test_show_and_raise_clears_the_minimized_state_and_shows_the_window(plain_window: Any) -> None:
    window = plain_window(False, None)
    window.show()
    window.showMinimized()
    assert window.isMinimized()

    window.show_and_raise()

    assert not window.isMinimized()
    assert window.isVisible()


def test_show_and_raise_shows_a_hidden_window_and_keeps_other_window_states(plain_window: Any) -> None:
    window = plain_window(True, None)
    assert not window.isVisible()

    window.show_and_raise()

    assert window.isVisible()
    assert not window.isMinimized()


def a_runtime_with(**changes: Any) -> Any:
    from dataclasses import replace

    return replace(a_runtime(), **changes)


def test_the_shell_shows_the_settings_screen_only_with_a_gateway(make_shell: ShellFactory) -> None:
    from tests.unit.desktop.test_settings_view_model import FakeGateway

    without = make_shell(a_runtime(), with_tray=False)
    with_gateway = make_shell(a_runtime_with(settings=FakeGateway()), with_tray=False)

    assert without.window.sidebar.count() == 4
    assert with_gateway.window.sidebar.count() == 5
    assert with_gateway.window.sidebar.item(4).text() == "Configurações"


def test_the_shell_starts_with_the_window_by_default_and_without_it_in_the_background(
    make_shell: ShellFactory, tray_calls: dict[str, int]
) -> None:
    shown = make_shell(a_runtime(), with_tray=True)
    hidden = make_shell(a_runtime(), with_tray=True)

    hidden.start(show_window=False)
    shown.start()

    assert shown.window.isVisible()
    assert not hidden.window.isVisible()
    assert tray_calls["show"] == 2
    assert hidden.runtime.scheduler.starts == 1


def test_a_background_start_can_still_be_opened_from_the_tray(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime(), with_tray=True)
    shell.start(show_window=False)

    shell.tray.open_action.trigger()

    assert shell.window.isVisible()


def test_a_background_start_without_a_tray_still_shows_the_window(make_shell: ShellFactory) -> None:
    scheduler = FakeScheduler()
    shell = make_shell(a_runtime(scheduler=scheduler), with_tray=False)

    shell.start(show_window=False)

    assert shell.window.isVisible()
    assert scheduler.starts == 1


def test_a_background_start_with_a_tray_keeps_the_window_hidden(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime(), with_tray=True)

    shell.start(show_window=False)

    assert not shell.window.isVisible()


def test_a_second_start_is_ignored_even_with_another_window_flag(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime(), with_tray=True)
    shell.start(show_window=False)

    shell.start(show_window=True)

    assert not shell.window.isVisible()
    assert shell.runtime.scheduler.starts == 1


def test_a_missing_browser_shows_the_banner(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime_with(browser_installed=False), with_tray=False)

    assert not shell.window.banner.isHidden()
    assert shell.window.banner.text() == (
        "O navegador (Chromium) não está instalado; a coleta de preços não funciona. Abra Configurações para baixar."
    )


def test_an_installed_browser_shows_no_banner(make_shell: ShellFactory) -> None:
    assert make_shell(a_runtime_with(browser_installed=True), with_tray=False).window.banner.isHidden()


def test_the_browser_banner_joins_the_settings_problems(make_shell: ShellFactory) -> None:
    shell = make_shell(a_runtime_with(browser_installed=False, settings_problems=("um problema",)), with_tray=False)

    lines = shell.window.banner.text().splitlines()

    assert lines[0] == "um problema"
    assert "Chromium" in lines[1]


def test_the_check_builds_the_shell_without_starting_anything(qapp: QApplication, tray_calls: dict[str, int]) -> None:
    from cava.desktop.qt.app_shell import check

    scheduler = FakeScheduler()

    check(a_runtime(scheduler=scheduler))

    assert scheduler.starts == 0
    assert scheduler.stops == 0
    assert tray_calls == {"show": 0, "notify": 0}
    qapp.processEvents()


def test_the_runtime_defaults_keep_the_window_and_the_browser_as_before() -> None:
    runtime = a_runtime()

    assert runtime.start_in_background is False
    assert runtime.browser_installed is True
    assert runtime.workshop_cep_missing is False
    assert runtime.settings is None
    assert runtime.browser is None
