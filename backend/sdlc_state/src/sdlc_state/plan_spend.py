"""The plan's spend at a run's end (SDD §6.7, REQ-RUN-013; owner 2026-12-23).

The worker adds the run's own tally (priced at each served model, D-33) to `plan.spentUsd` in the same plan write as
the run record, so the spend only grows. At or over the plan's budget the same write pauses it (`paused-budget`,
`pausedReason: plan`), so nothing more is claimed; a complete or abandoned plan keeps its status, and a squad's pause
is its squad budget's to lift (M16d). Ported from sdlc-harness `spend.ts` `planSpend`, less its gateway pull.
"""

import math
from typing import Any

_DONE = frozenset({"complete", "abandoned"})


def add_run_spend(plan: dict[str, Any], usd: float) -> bool:
    """Adds a run's spend to the plan in place; True when the plan changed."""
    if not math.isfinite(usd) or usd < 0:
        raise ValueError(f"a run's spend is a non-negative amount in USD, not {usd!r}")
    if usd == 0:
        return False
    plan["spentUsd"] = round(float(plan.get("spentUsd", 0.0)) + usd, 6)
    budget = plan.get("budgetUsd")
    paused_for_squad = plan.get("status") == "paused-budget" and plan.get("pausedReason") == "squad"
    if plan.get("status") not in _DONE and not paused_for_squad and budget is not None and plan["spentUsd"] >= budget:
        plan["status"], plan["pausedReason"] = "paused-budget", "plan"
    return True
