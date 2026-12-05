"""VRPTW Solver - resolução exata do VRPTW via PLIM (PuLP/CBC).

Formulação baseada em fluxo em arcos de três índices (VRPTW1, Toth & Vigo, 2014).
"""

from .models import Instance, Node, Route, RouteStop, Solution
from .solver import solve_vrptw
from .validator import ValidationResult, validate_solution

__all__ = [
    "Instance",
    "Node",
    "Route",
    "RouteStop",
    "Solution",
    "ValidationResult",
    "solve_vrptw",
    "validate_solution",
]

__version__ = "0.1.0"
