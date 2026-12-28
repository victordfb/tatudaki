from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSysInfo
from PySide6.QtWidgets import QApplication, QMessageBox

from cava.desktop.qt import single_instance
from cava.desktop.qt.single_instance import InstanceLock, acquire


def test_a_second_acquire_while_the_lock_is_held_returns_none(qapp: QApplication, tmp_path: Path) -> None:
    lock_file = tmp_path / "cava.lock"
    first = acquire(lock_file, quiet=True)

    second = acquire(lock_file, quiet=True)

    assert first is not None
    assert second is None
    first.release()


def test_after_release_the_lock_can_be_taken_again(qapp: QApplication, tmp_path: Path) -> None:
    lock_file = tmp_path / "cava.lock"
    first = acquire(lock_file, quiet=True)
    assert first is not None

    first.release()
    again = acquire(lock_file, quiet=True)

    assert again is not None
    again.release()


def test_the_instance_lock_object_acquires_and_releases(qapp: QApplication, tmp_path: Path) -> None:
    holder = InstanceLock(tmp_path / "x.lock")
    other = InstanceLock(tmp_path / "x.lock")

    assert holder.acquire() is True
    assert other.acquire() is False
    holder.release()
    assert other.acquire() is True
    other.release()


def test_the_lock_file_of_a_process_that_is_gone_is_reclaimed(qapp: QApplication, tmp_path: Path) -> None:
    lock_file = tmp_path / "cava.lock"
    lock_file.write_text(f"99999999\ncava\n{QSysInfo.machineHostName()}\n", encoding="utf-8")

    lock = acquire(lock_file, quiet=True, stale_ms=1)

    assert lock is not None
    lock.release()


def test_a_quiet_second_launch_shows_no_message(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda parent, title, text: shown.append(text))
    held = acquire(tmp_path / "cava.lock", quiet=True)
    assert held is not None

    assert acquire(tmp_path / "cava.lock", quiet=True) is None

    assert shown == []
    held.release()


def test_a_second_launch_that_is_not_quiet_tells_the_person_in_pt_br(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(QMessageBox, "information", lambda parent, title, text: shown.append((title, text)))
    held = acquire(tmp_path / "cava.lock", quiet=False)
    assert held is not None

    assert acquire(tmp_path / "cava.lock", quiet=False) is None

    assert shown == [("Cava", "O Cava já está em execução. Procure o ícone na bandeja do sistema.")]
    held.release()


def test_the_stale_lock_time_default_is_thirty_seconds() -> None:
    assert single_instance.STALE_LOCK_MS == 30_000


def test_a_lock_in_a_folder_with_accents_and_spaces_works(qapp: QApplication, tmp_path: Path) -> None:
    folder = tmp_path / "João da Silva" / "Cava"
    folder.mkdir(parents=True)

    first = acquire(folder / "cava.lock", quiet=True)

    assert first is not None
    assert acquire(folder / "cava.lock", quiet=True) is None
    first.release()
