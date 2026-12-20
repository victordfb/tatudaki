from dataclasses import dataclass
from typing import Never

from cava.core.shared_kernel.messaging import Command, NoHandlerRegistered


@dataclass(frozen=True, slots=True)
class SomeCommand(Command[None, Never]):
    pass


def test_no_handler_registered_message_names_the_request_type() -> None:
    assert NoHandlerRegistered(SomeCommand).message == "No handler registered for SomeCommand"
