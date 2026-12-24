"""How a node run's turn ends its run and node (SDD §6.1 step 6, §6.7; owner 2026-12-23): one case per row."""

from typing import get_args

import pytest
from sdlc_runtime.gateway import BudgetRefused
from sdlc_runtime.outcome import FINISHES, Outcome, outcome
from sdlc_runtime.plugin import Ended
from strands.types.event_loop import StopReason


def test_a_finished_turn_ends_the_run_succeeded_and_its_node_awaits_its_gates() -> None:
    assert outcome("end_turn", Ended()) == Outcome("succeeded", "awaiting-gates")
    assert outcome("stop_sequence", Ended()) == Outcome("succeeded", "awaiting-gates")


def test_a_pause_for_a_person_leaves_the_run_and_its_node_running() -> None:
    assert outcome("interrupt", Ended()) == Outcome(None, "running", reason="waiting for a person's answer")


def test_a_worker_cancel_aborts_the_run_and_its_node_goes_back_to_pending() -> None:
    assert outcome("cancelled", Ended()) == Outcome("aborted", "pending", reason="the worker cancelled the run")


def test_a_raised_error_fails_the_run_and_its_node_goes_back_to_pending() -> None:
    """Named by its type: an exception's text can hold what a record must not."""
    assert outcome(None, Ended(), error=RuntimeError("token sk-abc")) == Outcome(
        "failed", "pending", reason="the run raised RuntimeError"
    )


def test_a_gateway_budget_refusal_pauses_the_run_at_its_budget_and_otherwise_fails_it() -> None:
    """SDD §6.7, D-33: only the run's own tally at its budget makes the gateway's refusal a pause."""
    refused = BudgetRefused("the gateway refused the call: budget_exceeded")
    assert outcome(None, Ended(), error=refused, at_budget=True) == Outcome("paused-budget", "paused-budget")
    assert outcome(None, Ended(), error=refused) == Outcome("failed", "pending", reason="the run raised BudgetRefused")


def test_a_model_call_the_plugin_failed_on_fails_the_run_though_the_turn_ended() -> None:
    failed = "the policy plugin failed on a model call: RuntimeError"
    assert outcome("end_turn", Ended(failed=failed)) == Outcome("failed", "pending", reason=failed)


@pytest.mark.parametrize("limit", ["turn-limit", "tool-call-limit"])
def test_a_run_at_its_limit_and_its_node_end_paused_limit_naming_it(limit: str) -> None:
    assert outcome("end_turn", Ended(limited=limit)) == Outcome("paused-limit", "paused-limit", paused_reason=limit)


def test_a_run_that_worked_at_its_budget_and_its_node_end_paused_budget() -> None:
    """§6.7: at the budget only reads and state tools run, the agent records where it stopped, the run pauses.
    `at_budget` is the tally at the run's or plan's budget before the turn's last model call: a last call that takes
    it there lets a finished turn finish (owner 2026-12-23)."""
    assert outcome("end_turn", Ended(), at_budget=True) == Outcome("paused-budget", "paused-budget")


def test_a_hold_past_its_bound_fails_the_run_and_blocks_its_node_with_the_reason() -> None:
    """M04's precedent: a node blocked by failed reviews ends its run failed."""
    held = "node N01 is still running (still held after 2 resumes)"
    assert outcome("end_turn", Ended(blocked=held)) == Outcome("failed", "blocked", reason=held)


def test_signals_together_end_the_run_by_the_first_that_applies() -> None:
    """An error, the plugin's failure and a cancel end the run; a pending ask waits; then the limit, the budget, the
    hold (owner 2026-12-23: with both reached the limit pauses it, and the budget pauses it again once reopened)."""
    every = Ended(limited="turn-limit", blocked="held", failed="the policy plugin failed on a model call: X")
    assert outcome("end_turn", every, error=ValueError(), at_budget=True).reason == "the run raised ValueError"
    assert outcome("cancelled", every, at_budget=True).run == "failed"
    assert outcome("cancelled", Ended(limited="turn-limit"), at_budget=True).run == "aborted"
    assert outcome("interrupt", Ended(limited="turn-limit"), at_budget=True).run is None
    assert outcome("end_turn", Ended(limited="turn-limit", blocked="held"), at_budget=True).run == "paused-limit"
    assert outcome("end_turn", Ended(blocked="held"), at_budget=True).run == "paused-budget"


@pytest.mark.parametrize("reason", sorted(set(get_args(StopReason)) - FINISHES - {"interrupt", "cancelled"}))
def test_every_other_strands_stop_reason_fails_the_run(reason: str) -> None:
    """Pinned to Strands 1.69.0: only a finished turn succeeds. The plugin lets the stop rules judge these (holding is
    the safe side there); here success is the side that must be earned."""
    assert outcome(reason, Ended()) == Outcome("failed", "pending", reason=f"the model stopped: {reason}")


def test_a_stop_reason_strands_adds_later_fails_the_run() -> None:
    assert outcome("a-reason-strands-adds-later", Ended()).run == "failed"


def test_the_finishes_are_strands_stop_reasons() -> None:
    assert set(get_args(StopReason)) >= FINISHES == {"end_turn", "stop_sequence"}
