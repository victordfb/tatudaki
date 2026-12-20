from dataclasses import dataclass
from typing import Never

import pytest

from cava.app.mediation import DuplicateHandlerRegistration, MediatrMediator
from cava.core.shared_kernel.messaging import Command, Mediator, NoHandlerRegistered, Query
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class GreetingQuery(Query[str, Never]):
    name: str


class GreetingQueryHandler:
    def handle(self, request: GreetingQuery) -> Result[str, Never]:
        return Ok(f"hello {request.name}")


@dataclass(frozen=True, slots=True)
class RenameCommand(Command[None, str]):
    new_name: str


class RenameCommandHandler:
    def __init__(self) -> None:
        self.received: list[str] = []

    def handle(self, request: RenameCommand) -> Result[None, str]:
        if not request.new_name:
            return Err("name must not be blank")
        self.received.append(request.new_name)
        return Ok(None)


@dataclass(frozen=True, slots=True)
class UnknownQuery(Query[int, Never]):
    pass


class StringAnnotatedHandler:
    def handle(self, request: "GreetingQuery") -> "Result[str, Never]":  # noqa: UP037 - string annotations on purpose
        return Ok("string annotations are fine")


class ExplodingHandler:
    def handle(self, request: GreetingQuery) -> Result[str, Never]:
        raise RuntimeError("handler bug")


class GreetingDirectory:
    def __init__(self, greeting: str) -> None:
        self.greeting = greeting


class InjectedGreetingQueryHandler:
    def __init__(self, directory: GreetingDirectory) -> None:
        self._directory = directory

    def handle(self, request: GreetingQuery) -> Result[str, Never]:
        return Ok(f"{self._directory.greeting} {request.name}")


def test_routes_a_query_to_its_handler() -> None:
    mediator = MediatrMediator()
    mediator.register(GreetingQuery, GreetingQueryHandler())

    assert mediator.send(GreetingQuery("ana")) == Ok("hello ana")


def test_routes_a_command_to_its_handler() -> None:
    mediator = MediatrMediator()
    handler = RenameCommandHandler()
    mediator.register(RenameCommand, handler)

    assert mediator.send(RenameCommand("bia")) == Ok(None)
    assert handler.received == ["bia"]


def test_returns_the_handlers_own_err_unchanged() -> None:
    mediator = MediatrMediator()
    mediator.register(RenameCommand, RenameCommandHandler())

    assert mediator.send(RenameCommand("")) == Err("name must not be blank")


def test_an_unregistered_request_is_an_err_value() -> None:
    mediator: Mediator = MediatrMediator()

    assert mediator.send(UnknownQuery()) == Err(NoHandlerRegistered(UnknownQuery))


def test_registering_the_same_request_type_twice_raises() -> None:
    mediator = MediatrMediator()
    mediator.register(GreetingQuery, GreetingQueryHandler())

    with pytest.raises(DuplicateHandlerRegistration, match="GreetingQuery"):
        mediator.register(GreetingQuery, StringAnnotatedHandler())


def test_registering_the_same_handler_class_for_another_request_type_raises() -> None:
    mediator = MediatrMediator()
    mediator.register(GreetingQuery, GreetingQueryHandler())

    with pytest.raises(DuplicateHandlerRegistration):
        mediator.register(UnknownQuery, GreetingQueryHandler())  # type: ignore[misc]


def test_two_mediators_do_not_see_each_others_handlers() -> None:
    first = MediatrMediator()
    second = MediatrMediator()
    first.register(GreetingQuery, GreetingQueryHandler())

    assert second.send(GreetingQuery("ana")) == Err(NoHandlerRegistered(GreetingQuery))

    second.register(GreetingQuery, StringAnnotatedHandler())

    assert first.send(GreetingQuery("ana")) == Ok("hello ana")
    assert second.send(GreetingQuery("ana")) == Ok("string annotations are fine")


def test_a_handler_with_string_annotations_still_routes() -> None:
    mediator = MediatrMediator()
    mediator.register(GreetingQuery, StringAnnotatedHandler())

    assert mediator.send(GreetingQuery("ana")) == Ok("string annotations are fine")


def test_an_exception_inside_a_handler_propagates() -> None:
    mediator = MediatrMediator()
    mediator.register(GreetingQuery, ExplodingHandler())

    with pytest.raises(RuntimeError, match="handler bug"):
        mediator.send(GreetingQuery("ana"))


def test_a_handler_with_a_constructor_dependency_is_used_as_registered() -> None:
    mediator = MediatrMediator()
    mediator.register(GreetingQuery, InjectedGreetingQueryHandler(GreetingDirectory("olá")))

    assert mediator.send(GreetingQuery("ana")) == Ok("olá ana")
