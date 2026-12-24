"""How a node run's turn ends its run and its node (SDD §6.1 step 6, §6.7; owner 2026-12-23).

The first row that applies decides:

| Signal | Run | Node |
|--------|-----|------|
| the gateway refused a call over budget, the tally at it | `paused-budget` | `paused-budget` |
| the invocation raised | `failed` | `pending` |
| the plugin failed on a model call | `failed` | `pending` |
| the worker cancelled it (wall time) | `aborted` | `pending` |
| a pending ask (interrupt) | goes on | `running` |
| the run at a turn or tool-call limit | `paused-limit` | `paused-limit`, with the limit |
| the run's tally at its run or plan budget before its last call | `paused-budget` | `paused-budget` |
| a stop rule's hold past its bound | `failed` | `blocked`, with the hold |
| a finished turn (`end_turn`, `stop_sequence`) | `succeeded` | `awaiting-gates` |
| any other stop reason | `failed` | `pending` |

The plugin lets the stop rules judge any stop reason but a pause, a cancel or a limit, as holding a finish is the
safe side there; here success is the side that must be earned, so only a finished turn succeeds. A failed run's node
goes back to `pending`, as `plan release` leaves it, for the orchestrator to dispatch again; its record stays.
"""

from dataclasses import dataclass
from typing import Literal

from sdlc_runtime.gateway import BudgetRefused
from sdlc_runtime.plugin import Ended

FINISHES = frozenset({"end_turn", "stop_sequence"})

RunStatus = Literal["succeeded", "failed", "aborted", "paused-budget", "paused-limit"]
NodeStatus = Literal["awaiting-gates", "pending", "running", "blocked", "paused-budget", "paused-limit"]


@dataclass(frozen=True)
class Outcome:
    """The run's end status (None: it goes on) and its node's, with the limit that paused it and why, if any."""

    run: RunStatus | None
    node: NodeStatus
    paused_reason: str | None = None
    reason: str | None = None


def outcome(
    stop_reason: str | None, ended: Ended, *, error: BaseException | None = None, at_budget: bool = False
) -> Outcome:
    """The outcome of a turn that stopped for `stop_reason` (None when it raised `error`), as the plugin saw it end.
    `at_budget`: the run's tally was at its run's or plan's budget before the turn's last model call, so the run worked
    at its budget; a last call that takes it there lets a finished turn finish (owner 2026-12-23)."""
    if isinstance(error, BudgetRefused) and at_budget:  # the gateway's cut-off at the run's own budget (§6.7)
        return Outcome("paused-budget", "paused-budget")
    if error is not None:  # by its type: an exception's text can hold what a record must not
        return Outcome("failed", "pending", reason=f"the run raised {type(error).__name__}")
    if ended.failed is not None:
        return Outcome("failed", "pending", reason=ended.failed)
    if stop_reason == "cancelled":
        return Outcome("aborted", "pending", reason="the worker cancelled the run")
    if stop_reason == "interrupt":
        return Outcome(None, "running", reason="waiting for a person's answer")
    if ended.limited is not None:  # before the budget (owner 2026-12-23): reopened, the budget pauses it again
        return Outcome("paused-limit", "paused-limit", paused_reason=ended.limited)
    if at_budget:
        return Outcome("paused-budget", "paused-budget")
    if ended.blocked is not None:
        return Outcome("failed", "blocked", reason=ended.blocked)
    if stop_reason in FINISHES:
        return Outcome("succeeded", "awaiting-gates")
    return Outcome("failed", "pending", reason=f"the model stopped: {stop_reason}")
