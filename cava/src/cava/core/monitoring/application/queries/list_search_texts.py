from dataclasses import dataclass
from typing import Never

from cava.core.shared_kernel.messaging import Query


@dataclass(frozen=True, slots=True)
class ListSearchTexts(Query[tuple[str, ...], Never]):
    """What a monitoring run searches every source with: one text per watched, listed or to-buy product, in order."""
