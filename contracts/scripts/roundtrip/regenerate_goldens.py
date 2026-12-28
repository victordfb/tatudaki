"""Rewrites the Python goldens (python/*.bin). Review the diff before committing."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixtures import FIXTURES, GOLDEN_DIR  # noqa: E402


def main() -> int:
    target = GOLDEN_DIR / "python"
    target.mkdir(parents=True, exist_ok=True)
    for name, build in FIXTURES.items():
        (target / f"{name}.bin").write_bytes(build().SerializeToString(deterministic=True))
    print(f"wrote {len(FIXTURES)} files to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
