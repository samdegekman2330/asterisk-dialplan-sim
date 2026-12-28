"""Asterisk dialplan simulator (standard library only)."""

from .parser import Context, Dialplan, DialplanError, Extension, Step, parse, parse_file
from .pattern import Pattern, PatternError, best_match
from .simulator import SimulationResult, Simulator, TraceStep, simulate

__version__ = "0.1.0"

__all__ = [
    "Context",
    "Dialplan",
    "DialplanError",
    "Extension",
    "Pattern",
    "PatternError",
    "SimulationResult",
    "Simulator",
    "Step",
    "TraceStep",
    "__version__",
    "best_match",
    "parse",
    "parse_file",
    "simulate",
]
