from dataclasses import dataclass
from typing import Never

from cava.app.composition_root import build_mediator
from cava.core.shared_kernel.messaging import Mediator, NoHandlerRegistered, Query
from cava.core.shared_kernel.result import Err


@dataclass(frozen=True, slots=True)
class NobodyHandlesThisQuery(Query[str, Never]):
    pass


def test_build_mediator_returns_a_working_mediator() -> None:
    mediator: Mediator = build_mediator()

    assert mediator.send(NobodyHandlesThisQuery()) == Err(NoHandlerRegistered(NobodyHandlesThisQuery))
