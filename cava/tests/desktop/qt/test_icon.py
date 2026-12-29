import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication

from cava.desktop.qt.tray import draw_icon_pixmap, make_icon
from tests.unit.packaging.packaging_support import PACKAGING, load_module


def test_the_icon_pixmap_has_the_asked_size_and_is_not_fully_transparent(qapp: QApplication) -> None:
    pixmap = draw_icon_pixmap(256)

    assert isinstance(pixmap, QPixmap)
    assert (pixmap.width(), pixmap.height()) == (256, 256)
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    assert any(image.pixelColor(x, y).alpha() > 0 for x in range(0, 256, 8) for y in range(0, 256, 8))
    assert image.pixelColor(0, 0).alpha() == 0
    assert image.pixelColor(128, 20).alpha() > 0


def test_the_tray_icon_is_still_a_non_null_qicon(qapp: QApplication) -> None:
    icon = make_icon()

    assert icon.isNull() is False
    assert icon.availableSizes()[0].width() == 64


@pytest.mark.parametrize("size", [16, 32, 64])
def test_the_pixmap_scales_to_any_size(qapp: QApplication, size: int) -> None:
    pixmap = draw_icon_pixmap(size)

    assert (pixmap.width(), pixmap.height()) == (size, size)


def test_the_icon_script_writes_a_real_ico_file(qapp: QApplication, tmp_path: Path) -> None:
    script = load_module(PACKAGING / "make_icon.py", "make_icon_under_test")
    target = tmp_path / "pasta com espaços" / "cava.ico"

    written = script.write_icon(target)

    assert written == target
    data = target.read_bytes()
    assert data
    assert data[:4] == b"\x00\x00\x01\x00"


def test_the_icon_script_main_takes_the_target_from_its_argument(
    qapp: QApplication, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = load_module(PACKAGING / "make_icon.py", "make_icon_main_under_test")
    target = tmp_path / "out.ico"

    assert script.main([str(target)]) == 0

    assert target.is_file()
    assert "out.ico" in capsys.readouterr().out


def test_the_icon_script_runs_as_a_program_with_the_inherited_environment(tmp_path: Path) -> None:
    target = tmp_path / "program.ico"
    environment = dict(os.environ)
    environment["QT_QPA_PLATFORM"] = "offscreen"

    result = subprocess.run(
        [sys.executable, str(PACKAGING / "make_icon.py"), str(target)],
        capture_output=True,
        text=True,
        env=environment,
        cwd=tmp_path,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert target.read_bytes()[:4] == b"\x00\x00\x01\x00"
