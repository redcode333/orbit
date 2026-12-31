"""Whose job this is. Empty means the owner's.

The engine sets it for the task that drives a job, and every task started from there inherits it,
so memory and the size of the team follow without being passed around.
"""

from contextvars import ContextVar

VISITOR: ContextVar[str] = ContextVar("orbit_visitor", default="")
