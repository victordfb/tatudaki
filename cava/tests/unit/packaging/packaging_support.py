import importlib.util
from pathlib import Path
from types import ModuleType

CAVA = Path(__file__).parents[3]
PACKAGING = CAVA / "packaging"
SRC = CAVA / "src"
REPOSITORY = CAVA.parent
WORKFLOW = REPOSITORY / ".github" / "workflows" / "cava-package.yml"


def load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def bundle_manifest() -> ModuleType:
    return load_module(PACKAGING / "bundle_manifest.py", "bundle_manifest_under_test")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")
