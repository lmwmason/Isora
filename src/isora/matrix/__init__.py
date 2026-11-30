"""Compatibility matrix: plan and execute combinations of Python and dependency versions."""

from .plan import (
    STRATEGIES,
    Cell,
    MatrixPlan,
    find_interpreter,
    parse_vary,
    plan_matrix,
    select_cells,
)
from .run import CellResult, run_matrix, tree_digest

__all__ = [
    "STRATEGIES",
    "Cell",
    "CellResult",
    "MatrixPlan",
    "find_interpreter",
    "parse_vary",
    "plan_matrix",
    "run_matrix",
    "select_cells",
    "tree_digest",
]
