from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from cava.core.planning.domain.plan_problem import PlanProblem, PlanSolution
from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class SolverGaveUp:
    status: str

    @property
    def message(self) -> str:
        return f"the solver stopped without a plan: {self.status}"


class PlanSolver(Protocol):
    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]:
        """The best plan for the problem's lines; the ones that cannot be bought together with the others are left out
        and named in the solution (BR-BP-23)."""
        ...
