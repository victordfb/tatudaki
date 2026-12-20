from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class Ok[T]:
    value: T

    def map[U](self, transform: Callable[[T], U]) -> Ok[U]:
        return Ok(transform(self.value))

    def map_err[F](self, transform: Callable[[Any], F]) -> Ok[T]:
        return self

    def and_then[U, F](self, next_step: Callable[[T], Result[U, F]]) -> Result[U, F]:
        return next_step(self.value)


@dataclass(frozen=True, slots=True)
class Err[E]:
    error: E

    def map[U](self, transform: Callable[[Any], U]) -> Err[E]:
        return self

    def map_err[F](self, transform: Callable[[E], F]) -> Err[F]:
        return Err(transform(self.error))

    def and_then[U, F](self, next_step: Callable[[Any], Result[U, F]]) -> Err[E]:
        return self


type Result[T, E] = Ok[T] | Err[E]
