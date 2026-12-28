"""`sdlc evals run [suite]` (carried REQ-QA-003, D-73): the eval cases on the eval host, under a cost cap.

Configured from the environment as `run --local` is (the gateway, the test key, the run image, the egress proxy and
the run volume, under which each run has its scratch folder). Results go to `.build-logs/evals/<suite>/<UTC>/
aggregate-result.json`; a real run's are kept results, a fake one's never. Exit 0 when every case passed, 1 when one
failed or regressed, 2 at the cap (the result partial, carried from `tools/evals/run.sh`) and for invalid usage; with
`--json`, `partial` tells the two apart. The cap is a positive amount in USD of at most 10 (the owner's rule for a
paid run, carried from `changed.mjs`). The test gateway key is never printed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from policy_bundles import approved_bundle
from scripted_model import ScriptedModel, Text
from sdlc_cli.cli import EvalSeams, run
from sdlc_policy.compile import Bundle
from sdlc_worker.evals import HOST
from test_evals_runner import Local, fake
from test_local import KEY, config

PROMPT = """---
name: delegates-java
tags: [java-engineer]
max_turns: 30
runs: 1
timeout_seconds: 600
allowed_tools: [Agent]
---
Delegate this to the sdlc-backend:java-engineer agent and report its answer.
"""
DELEGATED = """---
type: tool_used
tool: subagent
input_match: '"agent_type": "sdlc-backend:java-engineer"'
---
"""
NAMES_IDS = """---
type: regex
pattern: 'REQ-[A-Z]+-\\d{3}'
---
"""


def env(tmp_path: Path) -> dict[str, str]:
    c = config(tmp_path)
    return {
        "SDLC_GATEWAY_URL": c.gateway_url,
        "SDLC_TEST_GATEWAY_KEY": KEY,
        "SDLC_RUN_IMAGE": c.image,
        "SDLC_EGRESS_PROXY": c.proxy,
        "SDLC_RUN_VOLUME": str(c.volume),
        "SDLC_MEMORY_ROOT": str(c.memory_root),
    }


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Bundle:
    return approved_bundle(tmp_path_factory.mktemp("approved"))


def evals_root(tmp_path: Path) -> Path:
    root = tmp_path / "evals"
    for rel, name in (("sdlc-backend/java-engineer/delegates", "delegates-java"), ("sdlc-core/critic/one", "one")):
        folder = root / rel
        (folder / "graders").mkdir(parents=True)
        (folder / "prompt.md").write_text(PROMPT.replace("delegates-java", name), encoding="utf-8")
        (folder / "graders" / "delegated.md").write_text(DELEGATED, encoding="utf-8")
        (folder / "graders" / "names-ids.md").write_text(NAMES_IDS, encoding="utf-8")
    return root


def sdlc(tmp_path: Path, bundle: Bundle, *argv: str, models: Any = None, **over: Any) -> tuple[int, str]:
    lines: list[str] = []
    seams = EvalSeams(
        env=over.pop("environ", env(tmp_path)),
        models=models or fake(),
        workspaces=Local,
        root=evals_root(tmp_path),
        logs=tmp_path / "logs",
        bundle=bundle,
    )
    code = run(["evals", "run", *argv], out=lines.append, evals=seams)
    text = "\n".join(lines)
    assert KEY not in text
    return code, text


def results(tmp_path: Path, suite: str) -> dict[str, Any]:
    [path] = (tmp_path / "logs" / suite).glob("*/aggregate-result.json")
    doc: dict[str, Any] = json.loads(path.read_text())
    return doc


def test_a_suite_runs_on_the_eval_host_prints_each_case_and_exits_0(tmp_path: Path, bundle: Bundle) -> None:
    code, text = sdlc(tmp_path, bundle, "sdlc-backend", "--runs", "1")
    assert code == 0, text
    assert "delegates-java: passed (1 of 1 runs, mean score 1.00)" in text
    assert "one:" not in text  # another suite's case
    doc = results(tmp_path, "sdlc-backend")
    assert doc["fake"] is True and [c["name"] for c in doc["cases"]] == ["delegates-java"]
    assert "aggregate-result.json" in text


def test_every_suite_runs_without_one_named(tmp_path: Path, bundle: Bundle) -> None:
    code, text = sdlc(tmp_path, bundle, "--runs", "1", "--json")
    assert code == 0, text
    data = json.loads(text)
    assert [c["name"] for c in data["cases"]] == ["delegates-java", "one"]
    assert [c["name"] for c in results(tmp_path, "all")["cases"]] == ["delegates-java", "one"]


def test_json_names_the_spend_the_cap_and_whether_the_result_is_partial(tmp_path: Path, bundle: Bundle) -> None:
    code, text = sdlc(tmp_path, bundle, "sdlc-backend", "--runs", "1", "--max-cost-usd", "2.5", "--json")
    data = json.loads(text)
    assert code == 0 and data["ok"] is True and data["partial"] is False
    assert data["cap"] == 2.5 and 0 < data["spentUsd"] < 2.5
    assert data["anthropicOnly"] is False and data["results"].endswith("aggregate-result.json")


def test_at_the_cap_the_result_is_partial_and_it_exits_2(tmp_path: Path, bundle: Bundle) -> None:
    code, text = sdlc(tmp_path, bundle, "sdlc-backend", "--max-cost-usd", "0.01", "--json", models=pricey())
    data = json.loads(text)
    assert code == 2 and data["ok"] is False and data["partial"] is True
    assert results(tmp_path, "sdlc-backend")["partial"] is True


def pricey() -> Any:
    """A host whose one answer reports a million tokens out: dearer than a cent on any route."""

    class Heavy(ScriptedModel):
        async def stream(self, *args: Any, **kwargs: Any) -> Any:
            async for event in super().stream(*args, **kwargs):
                if "metadata" in event:
                    event = {"metadata": {**event["metadata"], "usage": {"inputTokens": 1, "outputTokens": 10**6}}}
                yield event

    return fake(**{HOST: lambda: Heavy([Text("done")])})


def test_a_failing_case_exits_1(tmp_path: Path, bundle: Bundle) -> None:
    lazy = fake(**{HOST: lambda: ScriptedModel([Text("I did it myself for REQ-ACC-010.")])})
    code, text = sdlc(tmp_path, bundle, "sdlc-backend", "--runs", "1", models=lazy)
    assert code == 1 and "delegates-java: failed" in text


def test_case_runs_only_the_named_cases(tmp_path: Path, bundle: Bundle) -> None:
    code, text = sdlc(tmp_path, bundle, "--case", "one", "--runs", "1")
    assert code == 0 and "one: passed" in text and "delegates-java" not in text


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--max-cost-usd", "10.01"], "at most 10"),
        (["--max-cost-usd", "0"], "a positive amount in USD"),
        (["--max-cost-usd", "five"], "a positive amount in USD"),
        (["--max-cost-usd", "1.234"], "a positive amount in USD"),
        (["--pin", "harness/pin/nope"], "no pin harness/pin/nope"),
        (["--case", "nobody"], "no eval case nobody"),
        (["sdlc-nowhere"], "no eval suite sdlc-nowhere"),
        (["--runs", "0"], "--runs"),
    ],
)
def test_invalid_usage_exits_2_and_says_why(tmp_path: Path, bundle: Bundle, argv: list[str], message: str) -> None:
    code, text = sdlc(tmp_path, bundle, *argv)
    assert code == 2 and message in text, text
    assert not (tmp_path / "logs").exists()


def test_a_missing_variable_is_invalid_usage_naming_it(tmp_path: Path, bundle: Bundle) -> None:
    environ = {k: v for k, v in env(tmp_path).items() if k != "SDLC_GATEWAY_URL"}
    code, text = sdlc(tmp_path, bundle, "sdlc-backend", environ=environ)
    assert code == 2 and "SDLC_GATEWAY_URL" in text


def test_a_pin_runs_every_alias_on_it_and_says_when_every_call_reaches_the_anthropic_api(
    tmp_path: Path, bundle: Bundle
) -> None:
    pin = "harness/pin/anthropic/claude-sonnet-5-5"
    models = fake()
    code, text = sdlc(tmp_path, bundle, "sdlc-backend", "--runs", "1", "--pin", pin, "--json", models=models)
    assert code == 0, text
    data = json.loads(text)
    assert data["anthropicOnly"] is True and data["cases"][0]["model"] == pin
    assert {name for _, name, _ in models.asked} == {pin}  # the host, the delegate, the extractor


def test_a_model_register_it_cannot_read_fails_closed_and_runs_nothing(
    tmp_path: Path, bundle: Bundle, monkeypatch: pytest.MonkeyPatch
) -> None:  # changed.test.mjs:323: the model policy it cannot read fails closed (exit 2) and runs nothing
    import sdlc_cli.cli as cli

    checkout = tmp_path / "checkout"
    (checkout / "definitions" / "agents").mkdir(parents=True)
    (checkout / "governance").mkdir()
    (checkout / "governance" / "models.yaml").write_text("aliases: [not, a, register\n", encoding="utf-8")
    monkeypatch.setattr(cli, "_definitions", lambda: checkout / "definitions")
    code, text = sdlc(tmp_path, bundle, "sdlc-backend")
    assert code == 2 and text.startswith("error:"), text
    assert "Traceback" not in text and not (tmp_path / "logs").exists()
