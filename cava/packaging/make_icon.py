"""Writes `cava.ico` from the tray drawing: `QT_QPA_PLATFORM=offscreen uv run python packaging/make_icon.py [path]`."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication

from cava.desktop.qt.tray import draw_icon_pixmap

ICON_SIZE = 256


def write_icon(target: Path) -> Path:
    application = QGuiApplication.instance() or QGuiApplication([])
    target.parent.mkdir(parents=True, exist_ok=True)
    if not draw_icon_pixmap(ICON_SIZE).save(str(target), "ICO"):
        raise RuntimeError(f"could not write the icon to {target}")
    application.processEvents()
    return target


def main(arguments: list[str]) -> int:
    target = Path(arguments[0]) if arguments else Path(__file__).with_name("cava.ico")
    print(f"wrote {write_icon(target)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
