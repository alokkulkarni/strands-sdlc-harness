"""The plan's spend at a run's end (SDD §6.7, REQ-RUN-013; owner 2026-12-23): the worker adds the run's tally to
`plan.spentUsd` in the same plan write as the run record. Ported from sdlc-harness `spend.test.ts` where the rule
survives D-33; its gateway-pull cases (tags, spend key, gateway URL) are replaced by the runtime's own tally."""

from __future__ import annotations

from typing import Any

import pytest
from sdlc_state.plan_spend import add_run_spend


def plan(**over: Any) -> dict[str, Any]:
    return {"changeId": "CHG-0001", "status": "active", "budgetUsd": 10.0, **over}


def test_the_runs_spend_is_added_and_under_the_budget_the_plan_stays_active() -> None:
    """spend.test.ts:78."""
    p = plan(spentUsd=1.0)
    assert add_run_spend(p, 0.25) is True
    assert (p["spentUsd"], p["status"]) == (1.25, "active") and "pausedReason" not in p


def test_at_the_budget_the_same_write_pauses_the_plan_for_its_own_budget() -> None:
    """spend.test.ts:89: paused-budget, `pausedReason: plan` (REQ-RUN-013); nothing more is claimed."""
    p = plan(budgetUsd=1.0, spentUsd=0.75)
    assert add_run_spend(p, 0.25) is True
    assert (p["spentUsd"], p["status"], p["pausedReason"]) == (1.0, "paused-budget", "plan")


def test_a_run_that_spent_nothing_writes_nothing() -> None:
    """spend.test.ts:99."""
    p = plan(spentUsd=2.0)
    assert add_run_spend(p, 0.0) is False
    assert p == plan(spentUsd=2.0)


@pytest.mark.parametrize("usd", [-0.01, float("nan"), float("inf")])
def test_the_spend_never_goes_down_and_is_a_real_amount(usd: float) -> None:
    """spend.test.ts:124: the recorded spend never goes down."""
    p = plan(spentUsd=2.0)
    with pytest.raises(ValueError, match="amount"):
        add_run_spend(p, usd)
    assert p["spentUsd"] == 2.0


def test_a_budget_lowered_since_pauses_and_a_complete_plan_keeps_its_status() -> None:
    """spend.test.ts:137."""
    lowered = plan(budgetUsd=1.0, spentUsd=2.0)
    assert add_run_spend(lowered, 0.5) is True
    assert (lowered["status"], lowered["pausedReason"]) == ("paused-budget", "plan")
    done = plan(status="complete", budgetUsd=1.0, spentUsd=2.5)
    assert add_run_spend(done, 0.5) is True
    assert (done["status"], done["spentUsd"]) == ("complete", 3.0) and "pausedReason" not in done


def test_a_plan_without_a_budget_or_paused_for_its_squad_keeps_its_status() -> None:
    """No budget: nothing pauses (D-64). A squad's pause is the squad budget's to lift (M16d, REQ-SQD-007)."""
    unbudgeted = {"changeId": "CHG-0001", "status": "active"}
    assert add_run_spend(unbudgeted, 3.0) is True
    assert unbudgeted == {"changeId": "CHG-0001", "status": "active", "spentUsd": 3.0}
    squad = plan(status="paused-budget", pausedReason="squad", spentUsd=1.0)
    add_run_spend(squad, 0.5)
    assert (squad["status"], squad["pausedReason"]) == ("paused-budget", "squad")


def test_the_spend_is_rounded_to_a_millionth_of_a_dollar() -> None:
    """spend.ts: round(usd) to 1e-6, so repeated float sums stay exact enough to compare with a budget."""
    p = plan(spentUsd=0.1)
    add_run_spend(p, 0.2)
    assert p["spentUsd"] == 0.3
