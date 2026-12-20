from collections.abc import Iterator

import mediatr
import pytest


@pytest.fixture(autouse=True)
def isolated_mediatr_registry() -> Iterator[None]:
    saved_handlers = dict(mediatr.__handlers__)
    mediatr.__handlers__.clear()
    yield
    mediatr.__handlers__.clear()
    mediatr.__handlers__.update(saved_handlers)
