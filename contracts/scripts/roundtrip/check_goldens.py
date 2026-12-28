"""Parses the JVM goldens and compares the Python goldens with a fresh serialization.

Run with `python -I` and TATUDAKI_STUBS_DIR pointing at the generated stubs; no cava imports.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixtures import FIXTURES, GOLDEN_DIR  # noqa: E402

HINT = "run contracts/scripts/roundtrip/regenerate_goldens.py and review the diff"


def main() -> int:
    failures = []
    for name, build in FIXTURES.items():
        expected = build()
        jvm_path = GOLDEN_DIR / "jvm" / f"{name}.bin"
        python_path = GOLDEN_DIR / "python" / f"{name}.bin"
        parsed = type(expected)()
        parsed.ParseFromString(jvm_path.read_bytes())
        if parsed != expected:
            failures.append(f"{name}: the JVM payload parsed by Python differs from the fixture")
        if expected.SerializeToString(deterministic=True) != python_path.read_bytes():
            failures.append(f"{name}: python/{name}.bin drifted; {HINT}")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        return 1
    print(f"checked {len(FIXTURES)} messages: JVM goldens parse, Python goldens are stable")
    return 0


if __name__ == "__main__":
    sys.exit(main())
