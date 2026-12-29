"""The run's spend tally (SDD §6.7, D-33): each call priced at the model that served it, else at the dearest model of
the run's route's chain, from LiteLLM's price map at its exact pin; what the record and the plan get, and the budgets
`cost-guard` reads."""

from collections.abc import Mapping
from typing import Any

import litellm
import pytest
from sdlc_policy.engine import Run
from sdlc_runtime.gateway import Served
from sdlc_runtime.tally import PRICES, PricedTally

RUN = Run("run-1", "sdlc-core/spec-author", "core", "lite", "b" * 64)
CHAIN = ["eu.anthropic.claude-opus-5-5", "eu.anthropic.claude-sonnet-5-5", "eu.anthropic.claude-sonnet-4-6"]
OPUS = PRICES["eu.anthropic.claude-opus-5-5"]
SONNET_46 = PRICES["eu.anthropic.claude-sonnet-4-6"]
USAGE = {"inputTokens": 1000, "outputTokens": 200, "totalTokens": 1200}


def tally(**over: object) -> PricedTally:
    options: dict[str, object] = {"chain": CHAIN, "run_budget": None, "plan_spent": 0.0, "plan_budget": None}
    return PricedTally(**{**options, **over})  # type: ignore[arg-type]


def cost(price: Mapping[str, Any], usage: dict[str, int]) -> float:
    rates = float(price["input_cost_per_token"]), float(price["output_cost_per_token"])
    return usage["inputTokens"] * rates[0] + usage["outputTokens"] * rates[1]


def test_a_call_is_priced_at_the_model_that_served_it() -> None:
    t = tally()
    t.add(RUN, "harness/reasoning", USAGE, Served(None, "eu.anthropic.claude-sonnet-4-6", "bedrock"))
    assert t.total() == pytest.approx(cost(SONNET_46, USAGE))
    assert t.served() == [
        {
            "provider": "bedrock",
            "model": "eu.anthropic.claude-sonnet-4-6",
            "calls": 1,
            "inputTokens": 1000,
            "outputTokens": 200,
            "costUsd": round(cost(SONNET_46, USAGE), 6),
        }
    ]


def test_a_call_the_gateway_did_not_report_is_priced_at_the_dearest_model_of_the_chain() -> None:
    """D-33: never under-priced. A call no model is known for is recorded under its route, served by the gateway."""
    t = tally()
    t.add(RUN, "harness/reasoning", USAGE)
    t.add(RUN, "harness/reasoning", USAGE, Served(None, "eu.example.unpriced", "bedrock"))
    dearest = max(cost(PRICES[m], USAGE) for m in CHAIN)
    assert dearest == pytest.approx(cost(OPUS, USAGE))
    assert t.total() == pytest.approx(2 * dearest)
    assert [(s["provider"], s["model"], s["calls"]) for s in t.served()] == [
        ("bedrock", "eu.example.unpriced", 1),
        ("gateway", "harness/reasoning", 1),
    ]


def test_cache_reads_and_writes_are_priced_at_their_own_rates() -> None:
    usage = {**USAGE, "cacheReadInputTokens": 5000, "cacheWriteInputTokens": 100}
    t = tally()
    t.add(RUN, "harness/reasoning", usage, Served(None, "eu.anthropic.claude-opus-5-5", "bedrock"))
    expected = (
        cost(OPUS, USAGE) + 5000 * OPUS["cache_read_input_token_cost"] + 100 * OPUS["cache_creation_input_token_cost"]
    )
    assert t.total() == pytest.approx(expected)
    assert t.served()[0]["cacheReadTokens"] == 5000


def test_the_budgets_cost_guard_reads_are_the_runs_and_the_plans_counting_earlier_turns() -> None:
    t = tally(run_budget=2.0, plan_spent=5.0, plan_budget=10.0, earlier=0.5)
    t.add(RUN, "harness/reasoning", USAGE, Served(None, "eu.anthropic.claude-opus-5-5", "bedrock"))
    spent = cost(OPUS, USAGE)
    run, plan = t.spend()
    assert (run.what, run.budget, plan.what, plan.budget) == ("run", 2.0, "plan", 10.0)
    assert run.spent == pytest.approx(0.5 + spent)
    assert plan.spent == pytest.approx(5.0 + spent)


def test_take_hands_over_what_was_added_since_and_the_budgets_still_count_it() -> None:
    """An interrupt then a finish in one process: the record and the plan get each call once."""
    t = tally(run_budget=100.0)
    served = Served(None, "eu.anthropic.claude-opus-5-5", "bedrock")
    t.add(RUN, "harness/reasoning", USAGE, served)
    first = t.take()
    t.add(RUN, "harness/reasoning", USAGE, served)
    second = t.take()
    assert first.usd == pytest.approx(cost(OPUS, USAGE)) and second.usd == pytest.approx(cost(OPUS, USAGE))
    assert first.served[0]["calls"] == 1 and second.served[0]["calls"] == 1
    assert t.take().usd == 0 and t.take().served == []
    assert t.spend()[0].spent == pytest.approx(2 * cost(OPUS, USAGE))


@pytest.mark.parametrize(
    ("over", "expected"),
    [
        ({"run_budget": 0.0001}, True),  # the first call alone took it past: worked at it from the second
        ({"run_budget": 1000.0}, False),
        ({"plan_budget": 0.0001}, True),
    ],
)
def test_at_budget_is_the_tally_at_a_budget_before_its_last_call(over: dict[str, float], expected: bool) -> None:
    """Owner 2026-12-23: a last call that takes the tally to the budget lets a finished turn finish."""
    t = tally(**over)
    served = Served(None, "eu.anthropic.claude-opus-5-5", "bedrock")
    t.add(RUN, "harness/reasoning", USAGE, served)
    assert not t.at_budget()  # its only call took it there
    t.add(RUN, "harness/reasoning", USAGE, served)
    assert t.at_budget() is expected


def test_with_no_call_made_at_budget_reads_what_the_run_and_plan_had_spent() -> None:
    assert tally(run_budget=0.5, earlier=0.5).at_budget()
    assert tally(plan_budget=3.0, plan_spent=3.0).at_budget()
    assert not tally(run_budget=0.5, earlier=0.4).at_budget()


def test_a_chain_model_with_no_price_is_refused_when_the_tally_is_made() -> None:
    with pytest.raises(ValueError, match=r"no price for eu\.example\.nothing"):
        tally(chain=["eu.example.nothing"])


def test_prices_are_the_map_bundled_at_litellms_pin_never_one_fetched_at_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LiteLLM fetches its map from its main branch at import unless told not to: a budget's prices would move under
    the pin (security review 2026-12-24)."""
    monkeypatch.setitem(litellm.model_cost, "eu.anthropic.claude-opus-5-5", {"input_cost_per_token": 1.0})
    t = tally()
    t.add(RUN, "harness/reasoning", USAGE, Served(None, "eu.anthropic.claude-opus-5-5", "bedrock"))
    assert t.total() == pytest.approx(cost(OPUS, USAGE))


def test_a_refused_call_is_the_last_call_so_at_budget_counts_every_call_priced() -> None:
    """The gateway refused the call after the one that took the tally to its budget: that call priced nothing, so
    the run worked at its budget (security review 2026-12-24)."""
    t = tally(run_budget=0.0001)
    t.add(RUN, "harness/reasoning", USAGE, Served(None, "eu.anthropic.claude-opus-5-5", "bedrock"))
    assert not t.at_budget()
    assert t.at_budget(refused=True)
    assert not tally(run_budget=1000.0).at_budget(refused=True)


def test_a_tally_prices_from_the_map_it_is_given_overrides_included() -> None:
    fable = "global.anthropic.claude-fable-5-2"
    rate = {"input_cost_per_token": 8e-06, "output_cost_per_token": 4e-05}
    t = tally(chain=[fable], prices={**PRICES, fable: rate})
    t.add(RUN, "harness/pin/claude-fable-5-2", USAGE, Served(None, fable, "bedrock"))
    assert t.total() == pytest.approx(cost(rate, USAGE))
    with pytest.raises(ValueError, match="no price for global"):
        tally(chain=[fable])


# --- calls on the run's key no policy plugin sees: the memory extractor, the web_fetch summarizer (owner 2026-12-24)


def test_a_tallied_model_adds_each_streamed_calls_usage_to_the_runs_tally() -> None:
    from scripted_model import ScriptedModel, Text
    from sdlc_runtime.tally import Tallied
    from strands import Agent

    t = tally()
    inner = ScriptedModel([Text("a fact")], [Text("another")])
    model = Tallied(inner, t, RUN, "harness/bounded")
    Agent(model=model, callback_handler=None)("extract")  # no policy plugin, as the summarizer's reader
    Agent(model=model, callback_handler=None)("extract")
    usage = {"inputTokens": 3, "outputTokens": 2}
    assert t.total() == pytest.approx(2 * max(cost(PRICES[m], usage) for m in CHAIN))
    assert [(s["model"], s["calls"]) for s in t.served()] == [("harness/bounded", 2)]
    model.update_config(max_tokens=10)
    assert model.get_config() == inner.get_config()
    asked = object()
    inner.structured_output = lambda *args, **kwargs: asked  # type: ignore[method-assign,assignment]
    assert model.structured_output(object, []) is asked  # passed through, untallied


def test_a_side_call_after_the_runs_last_call_is_not_its_last_call_for_at_budget() -> None:
    """The memory extractor spends after the turn: a finish whose own last call reached the budget still finishes."""
    t = tally(run_budget=0.0001)
    served = Served(None, "eu.anthropic.claude-opus-5-5", "bedrock")
    t.add(RUN, "harness/reasoning", USAGE, served)  # the turn's last call takes the run to its budget
    t.add(RUN, "harness/bounded", USAGE, side=True)  # the extractor, after it
    assert not t.at_budget()
    assert t.at_budget(refused=True)  # a refused last call: everything priced counts
    t.add(RUN, "harness/reasoning", USAGE, served)  # a further call of the run's own: it worked at its budget
    assert t.at_budget()
