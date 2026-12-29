import os
import sys

# A windowed executable has no console: both streams are None until pointed somewhere that swallows writes.
for _name in ("stdout", "stderr"):
    if getattr(sys, _name) is None:
        setattr(sys, _name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115

from cava.app.desktop_launch import application  # noqa: E402

raise SystemExit(application())
