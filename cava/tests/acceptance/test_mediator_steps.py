from dataclasses import dataclass
from typing import Any, Never

from pytest_bdd import given, scenarios, then, when

from cava.app.mediation import MediatrMediator
from cava.core.shared_kernel.messaging import Command, Mediator, NoHandlerRegistered, Query
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios("mediator.feature")


@dataclass(frozen=True, slots=True)
class PingQuery(Query[str, Never]):
    pass


class PingQueryHandler:
    def handle(self, request: PingQuery) -> Result[str, Never]:
        return Ok("pong")


@dataclass(frozen=True, slots=True)
class UnhandledCommand(Command[None, Never]):
    pass


@given("a handler registered for PingQuery", target_fixture="mediator")
def mediator_with_ping_handler() -> Mediator:
    mediator = MediatrMediator()
    mediator.register(PingQuery, PingQueryHandler())
    return mediator


@when("PingQuery is dispatched through the mediator port", target_fixture="result")
def dispatch_ping(mediator: Mediator) -> Result[str, NoHandlerRegistered]:
    return mediator.send(PingQuery())


@then('the result is Ok("pong")')
def result_is_pong(result: Result[str, NoHandlerRegistered]) -> None:
    assert result == Ok("pong")


@when("a command with no registered handler is dispatched", target_fixture="result")
def dispatch_unhandled_command() -> Result[None, NoHandlerRegistered]:
    mediator: Mediator = MediatrMediator()
    return mediator.send(UnhandledCommand())


@then("the mediator returns Err(NoHandlerRegistered) naming the command type")
def mediator_returns_no_handler_registered(result: Result[Any, NoHandlerRegistered]) -> None:
    assert result == Err(NoHandlerRegistered(UnhandledCommand))
    match result:
        case Err(error):
            assert "UnhandledCommand" in error.message
        case Ok():
            raise AssertionError("expected an Err")
