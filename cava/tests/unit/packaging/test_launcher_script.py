import os
import sys
from pathlib import Path

import pytest

from tests.unit.packaging.packaging_support import PACKAGING

LAUNCHER = PACKAGING / "launcher.py"


def guard_snippet() -> str:
    source = LAUNCHER.read_text(encoding="utf-8")
    return source.split("from cava.app.desktop_launch", 1)[0]


def test_the_guard_runs_before_anything_from_cava_is_imported() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")

    assert source.index("os.devnull") < source.index("from cava.app.desktop_launch")


def test_a_windowed_executable_gets_its_missing_streams_pointed_at_devnull(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    exec(compile(guard_snippet(), str(LAUNCHER), "exec"), {})

    assert sys.stdout is not None
    assert sys.stderr is not None
    assert sys.stdout.name == os.devnull
    assert sys.stderr.name == os.devnull
    sys.stdout.write("swallowed")
    sys.stderr.write("swallowed")
    sys.stdout.close()
    sys.stderr.close()


def test_existing_streams_are_left_alone(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    out = (tmp_path / "out").open("w", encoding="utf-8")
    err = (tmp_path / "err").open("w", encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)

    exec(compile(guard_snippet(), str(LAUNCHER), "exec"), {})

    assert sys.stdout is out
    assert sys.stderr is err
    out.close()
    err.close()
