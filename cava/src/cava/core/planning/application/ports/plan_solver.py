from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from cava.core.planning.domain.plan_problem import PlanProblem, PlanSolution
from cava.core.shared_kernel.result import Result


@dataclass(frozen=True, slots=True)
class NoFeasiblePlan:
    @property
    def message(self) -> str:
        return "no combination of offers covers every line"


@dataclass(frozen=True, slots=True)
class SolverGaveUp:
    status: str

    @property
    def message(self) -> str:
        return f"the solver stopped without a plan: {self.status}"


type SolverFailure = NoFeasiblePlan | SolverGaveUp


class PlanSolver(Protocol):
    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverFailure]: ...
