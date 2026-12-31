"""The Pydantic models of the carried schemas (REQ-STA-004), ported from sdlc-harness schemas.test.ts.

The oracle test is the main one: every model accepts exactly the documents its carried JSON Schema
accepts, over the examples, fixtures and negative cases and their one-change variants.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from core_oracle import (
    DATA,
    EXAMPLES,
    EXECUTORS,
    FIXTURES,
    NOT_PORTED,
    REPO,
    corpus,
    reference_schemas,
    reference_validators,
    variants,
)
from sdlc_core.issues import Issue
from sdlc_core.schemas import SCHEMA_NAMES, model_for, validate_schema

PORTED = sorted(name for name in reference_schemas() if name not in NOT_PORTED)
# New here, tested in test_governance_schemas.py: build hosts (SDD §6.5); in test_m07_schemas.py: the run request
# (D-96) and the role map (D-98). The register keeps its name at version 2 (D-45); the oracle derives its reference
# from version 1.
NEW = ["build-hosts", "role-map", "run-request"]
# Carried examples that the port refuses by decision: the version 1 register (D-45) and run record (D-52).
SUPERSEDED = {"models.yaml", "run.json"}
PORTED_EXAMPLES = {
    file: schema for file, schema in EXAMPLES.items() if schema not in NOT_PORTED and file not in SUPERSEDED
}


def test_knows_every_ported_schema() -> None:
    assert sorted(SCHEMA_NAMES) == sorted(PORTED + NEW)


def test_rejects_an_unknown_schema_name() -> None:
    with pytest.raises(KeyError, match="unknown schema"):
        validate_schema("nope", {})


def test_every_example_file_is_mapped() -> None:
    files = sorted(path.name for path in (DATA / "examples").iterdir() if "." in path.name)
    assert files == sorted(EXAMPLES)


@pytest.mark.parametrize(("file", "schema"), sorted(PORTED_EXAMPLES.items()))
def test_example_validates(file: str, schema: str) -> None:
    from sdlc_core.load import read_data

    result = validate_schema(schema, read_data(DATA / "examples" / file))
    assert result.issues == []
    assert result.ok


@pytest.mark.parametrize("schema", PORTED)
def test_rejects_at_least_two_negative_cases(schema: str) -> None:
    cases = [doc for name, source, doc in corpus() if name == schema and source.startswith("negative/")]
    assert len(cases) >= 2
    for doc in cases:
        result = validate_schema(schema, doc)
        assert not result.ok
        assert result.issues
        assert result.issues[0].rule == "schema"


@pytest.mark.parametrize(("file", "schema"), sorted(PORTED_EXAMPLES.items()))
def test_example_round_trips(file: str, schema: str) -> None:
    from sdlc_core.load import read_data

    data = read_data(DATA / "examples" / file)
    model = model_for(schema).model_validate(data)
    assert model.model_dump(by_alias=True, exclude_unset=True) == data


HARNESS_FILES = sorted(
    str(path.relative_to(REPO)) for path in (REPO / "fixtures").glob("*/.harness/**/*") if path.is_file()
)


@pytest.mark.parametrize("file", HARNESS_FILES)
def test_every_fixture_harness_file_validates(file: str) -> None:
    """M03 exit criterion: every carried fixture's `.harness/` files validate."""
    from sdlc_core.load import read_data

    assert file in FIXTURES, f"{file} is not mapped to a schema in core_oracle.FIXTURES"
    result = validate_schema(FIXTURES[file], read_data(REPO / file))
    assert result.issues == []


# M03 exit criterion (REQ-STA-004, ADR-0011): the schemas whose profile enum gains `smart`.
SMART = [
    "evidence-pack",
    "harness-config",
    "harness-plan",
    "platform",
    "profile",
    "run-record",
    "squad",
    "workspace-manifest",
]


def _has_smart(node: Any) -> bool:
    if isinstance(node, dict):
        return node.get("enum") == ["lite", "regulated", "smart"] or any(map(_has_smart, node.values()))
    return isinstance(node, list) and any(map(_has_smart, node))


def test_smart_is_added_in_exactly_the_planned_schemas() -> None:
    assert sorted(name for name, schema in reference_schemas().items() if _has_smart(schema)) == SMART


@pytest.mark.parametrize("schema", SMART)
def test_smart_validates(schema: str) -> None:
    """Some document of each schema validates with `smart` where it had `lite` or `regulated`."""
    validators = reference_validators()
    swapped = [
        variant
        for name, source, doc in corpus()
        if name == schema and not source.startswith("negative/")
        for label, variant in variants(doc, reference_schemas()[schema])
        if label.endswith(':="smart"')
    ]
    accepted = [variant for variant in swapped if validators[schema].is_valid(variant)]
    assert accepted
    assert all(validate_schema(schema, variant).ok for variant in accepted)


def test_extras_are_valid_and_name_a_schema() -> None:
    validators = reference_validators()
    extras = [(name, source, doc) for name, source, doc in corpus() if source.startswith("extra/")]
    assert extras
    for name, source, doc in extras:
        assert name in validators, source
        assert validators[name].is_valid(doc), source


def test_issue_paths_are_json_pointers() -> None:
    issues = validate_schema("state-lock", {"zz/odd~key": 1}).issues
    assert all(isinstance(issue, Issue) and issue.path.startswith("/") for issue in issues)
    assert any(issue.path == "/zz~1odd~0key" for issue in issues)


def _disagreements(schema: str) -> Iterator[tuple[str, str, bool]]:
    reference = reference_validators()[schema]
    schemas = reference_schemas()
    for name, source, doc in corpus():
        if name != schema:
            continue
        for label, variant in variants(doc, schemas[schema]):
            expected = reference.is_valid(variant)
            if validate_schema(schema, variant).ok != expected:
                yield source, label, expected


@pytest.mark.parametrize("schema", PORTED)
def test_model_agrees_with_the_carried_schema(schema: str) -> None:
    wrong: list[Any] = []
    for disagreement in _disagreements(schema):
        wrong.append(disagreement)
        if len(wrong) == 20:
            break
    assert wrong == [], f"{schema}: (source, variant, reference verdict) where the model differs"


# ADR-0012 (REQ-STA-004: an addition that keeps existing files valid is an ADR): an abandoned change's index entry
# records who abandoned it, why and when (carried SH-02 §6)
ABANDONMENT = {"by": "dev", "reason": "the wrong vehicle for this work", "at": "2026-12-16T10:00:00Z"}


def _abandoned(abandonment: Any) -> dict[str, Any]:
    from sdlc_core.load import read_data

    return {**read_data(DATA / "examples" / "feature.json"), "status": "abandoned", "abandonment": abandonment}


def test_an_abandoned_entry_records_who_why_and_when() -> None:
    assert validate_schema("feature", _abandoned(ABANDONMENT)).ok
    assert reference_validators()["feature"].is_valid(_abandoned(ABANDONMENT))


@pytest.mark.parametrize(
    "abandonment",
    [
        {k: v for k, v in ABANDONMENT.items() if k != "by"},
        {k: v for k, v in ABANDONMENT.items() if k != "at"},
        {**ABANDONMENT, "reason": ""},
        {**ABANDONMENT, "reason": "x" * 201},
        {**ABANDONMENT, "at": "yesterday"},
        {**ABANDONMENT, "ref": "https://example.invalid"},
    ],
)
def test_an_abandonment_without_who_why_or_when_or_with_more_is_refused(abandonment: dict[str, str]) -> None:
    assert not validate_schema("feature", _abandoned(abandonment)).ok
    assert not reference_validators()["feature"].is_valid(_abandoned(abandonment))


# D-52, owner (2026-12-17): the run record at version 2, the node run's fields the plan write fills; M06 adds the rest
RUN = {
    "schemaVersion": 2,
    "runId": "run-m3k2x",
    "changeId": "CHG-0001",
    "node": "N06-design-ux",
    "agent": "ux-designer",
    "attempt": 1,
    "status": "running",
    "startedAt": "2026-12-17T10:00:00.000Z",
}


def test_a_version_2_run_record_needs_only_the_node_runs_fields() -> None:
    assert validate_schema("run-record", RUN).ok
    assert reference_validators()["run-record"].is_valid(RUN)
    ended = {**RUN, "status": "released", "endedAt": "2026-12-17T10:05:00.000Z", "durationMs": 300000}
    assert validate_schema("run-record", {**ended, "profile": "smart", "executor": "copilot-cli"}).ok


def test_the_version_1_example_is_refused() -> None:
    from sdlc_core.load import read_data

    assert not validate_schema("run-record", read_data(DATA / "examples" / "run.json")).ok


@pytest.mark.parametrize(
    "run",
    [
        {k: v for k, v in RUN.items() if k != "attempt"},
        {k: v for k, v in RUN.items() if k != "agent"},
        {**RUN, "schemaVersion": 1},
        {**RUN, "runId": "../escape"},
        {**RUN, "runId": "a/b"},
        {**RUN, "runId": ".hidden"},
        {**RUN, "runId": ""},
        {**RUN, "runId": "r" * 129},
        {**RUN, "attempt": 0},
        {**RUN, "status": "complete"},
        {**RUN, "durationMs": -1},
        {**RUN, "usage": {"costUsd": 0}},
    ],
)
def test_a_run_record_outside_version_2_is_refused(run: dict[str, Any]) -> None:
    assert not validate_schema("run-record", run).ok
    assert not reference_validators()["run-record"].is_valid(run)


# ADR-0013 (D-61): the Strands worker is an executor, added to every executor enum (an addition, no bump: D-45)
def _plan_with(**node: Any) -> dict[str, Any]:
    from sdlc_core.load import read_data

    plan: dict[str, Any] = read_data(DATA / "examples" / "plan.json")
    plan["nodes"][0] = {**plan["nodes"][0], **node}
    return plan


def _strands_docs() -> Iterator[tuple[str, Any]]:
    from sdlc_core.load import read_data

    yield "run-record", {**RUN, "executor": "strands"}
    yield "harness-plan", _plan_with(executor="strands")
    claim = {"runId": "run-m3k2x", "executor": "strands", "leaseUntil": "2026-12-23T12:00:00Z"}
    yield "harness-plan", _plan_with(status="running", claim=claim)
    evidence = read_data(DATA / "examples" / "evidence.json")
    evidence["plan"]["nodes"][0]["executor"] = "strands"
    yield "evidence-pack", evidence
    config = read_data(DATA / "examples" / "config.yaml")
    yield "harness-config", {**config, "executors": [*config["executors"], "strands"]}


@pytest.mark.parametrize(("schema", "doc"), list(_strands_docs()))
def test_strands_is_an_executor_wherever_executors_are_named(schema: str, doc: Any) -> None:
    assert validate_schema(schema, doc).issues == []
    assert reference_validators()[schema].is_valid(doc)


def test_every_carried_executor_still_validates() -> None:
    for executor in EXECUTORS:
        assert validate_schema("run-record", {**RUN, "executor": executor}).ok, executor
        assert reference_validators()["run-record"].is_valid({**RUN, "executor": executor}), executor
        assert validate_schema("harness-plan", _plan_with(executor=executor)).ok, executor
        assert reference_validators()["harness-plan"].is_valid(_plan_with(executor=executor)), executor


# ADR-0013 (D-63): the agent run's fields M06's worker adds to the version 2 run record, all optional (D-45)
AGENT_RUN: dict[str, Any] = {
    **RUN,
    "executor": "strands",
    "model": {"alias": "harness/spec", "route": "harness/reasoning"},
    "served": [
        {
            "provider": "bedrock",
            "model": "eu.anthropic.claude-opus-5-5",
            "calls": 3,
            "inputTokens": 9000,
            "outputTokens": 700,
            "cacheReadTokens": 6000,
            "costUsd": 0.06,
        },
    ],
    "spend": {"costUsd": 0.06, "source": "tally"},
    "definitionsCommit": "0123456789abcdef0123456789abcdef01234567",
    "strandsVersion": "1.69.0",
    "policyBundle": "ab" * 32,
    "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
    "spanId": "00f067aa0ba902b7",
}


def test_a_run_record_holds_the_agent_runs_alias_route_served_models_and_tally() -> None:
    assert validate_schema("run-record", AGENT_RUN).issues == []
    assert reference_validators()["run-record"].is_valid(AGENT_RUN)


def test_a_run_on_the_economy_route_with_no_call_served_is_recorded() -> None:
    run = {**AGENT_RUN, "model": {"alias": "harness/coder", "route": "harness/economy"}, "served": []}
    assert validate_schema("run-record", run).ok
    assert reference_validators()["run-record"].is_valid(run)


@pytest.mark.parametrize("reason", ["turn-limit", "tool-call-limit"])
def test_a_run_paused_at_a_limit_names_the_limit(reason: str) -> None:
    run = {**AGENT_RUN, "status": "paused-limit", "pausedReason": reason}
    assert validate_schema("run-record", run).ok
    assert reference_validators()["run-record"].is_valid(run)


@pytest.mark.parametrize(
    "run",
    [
        {**AGENT_RUN, "status": "paused-limit"},
        {**AGENT_RUN, "pausedReason": "turn-limit"},
        {**AGENT_RUN, "status": "paused-budget", "pausedReason": "turn-limit"},
        {**AGENT_RUN, "status": "paused-limit", "pausedReason": "budget"},
        {**AGENT_RUN, "model": {"alias": "harness/spec"}},
        {**AGENT_RUN, "model": {"alias": "harness/spec", "route": "harness/fable"}},
        {**AGENT_RUN, "model": {"alias": "claude-opus-5-5", "route": "harness/reasoning"}},
        {**AGENT_RUN, "model": {**AGENT_RUN["model"], "provider": "bedrock"}},
        {**AGENT_RUN, "served": [{**AGENT_RUN["served"][0], "calls": 0}]},
        {**AGENT_RUN, "served": [{k: v for k, v in AGENT_RUN["served"][0].items() if k != "costUsd"}]},
        {**AGENT_RUN, "served": [{**AGENT_RUN["served"][0], "outputTokens": -1}]},
        {**AGENT_RUN, "spend": {"costUsd": 0.06, "source": "gateway"}},
        {**AGENT_RUN, "spend": {"costUsd": -0.01, "source": "tally"}},
        {**AGENT_RUN, "definitionsCommit": "0123456"},
        {**AGENT_RUN, "strandsVersion": "latest"},
        {**AGENT_RUN, "policyBundle": "AB" * 32},
        {**AGENT_RUN, "traceId": "0" * 31},
        {**AGENT_RUN, "spanId": "0" * 17},
        {**AGENT_RUN, "executor": "worker"},
    ],
)
def test_a_run_records_agent_run_fields_are_refused_when_malformed(run: dict[str, Any]) -> None:
    assert not validate_schema("run-record", run).ok
    assert not reference_validators()["run-record"].is_valid(run)


# ADR-0013 (D-63): a plan node paused at a limit, and the limits a person raises to resume it (REQ-RUN-017)
@pytest.mark.parametrize(
    "node",
    [
        {"status": "paused-limit", "pausedReason": "turn-limit"},
        {"status": "paused-limit", "pausedReason": "tool-call-limit", "limits": {"maxToolCalls": 400}},
        {"status": "ready", "limits": {"maxTurns": 150, "maxToolCalls": 500}},
    ],
)
def test_a_plan_node_pauses_at_a_limit_and_carries_raised_limits(node: dict[str, Any]) -> None:
    plan = _plan_with(**node)
    assert validate_schema("harness-plan", plan).issues == []
    assert reference_validators()["harness-plan"].is_valid(plan)


@pytest.mark.parametrize(
    "node",
    [
        {"status": "paused-limit"},
        {"status": "ready", "pausedReason": "turn-limit"},
        {"status": "paused-limit", "pausedReason": "attempts"},
        {"limits": {}},
        {"limits": {"maxTurns": 0}},
        {"limits": {"maxTurns": 1.5}},
        {"limits": {"maxTokens": 1000}},
    ],
)
def test_a_plan_nodes_limits_and_paused_reason_are_refused_when_malformed(node: dict[str, Any]) -> None:
    plan = _plan_with(**node)
    assert not validate_schema("harness-plan", plan).ok
    assert not reference_validators()["harness-plan"].is_valid(plan)


def test_the_oracle_refuses_step_down_where_the_model_does() -> None:
    from sdlc_core.load import read_data

    doc = read_data(DATA / "governance" / "models.yaml")
    critic = {**doc["aliases"]["harness/coder"]}
    critic["bindings"] = {"strands": {"route": "harness/reasoning", "stepDown": True}}
    refused = {**doc, "aliases": {**doc["aliases"], "harness/critic": critic}}
    assert not reference_validators()["model-register"].is_valid(refused)
    assert not validate_schema("model-register", refused).ok


def test_an_evidence_packs_plan_node_may_be_paused_at_a_limit() -> None:
    from sdlc_core.load import read_data

    evidence = read_data(DATA / "examples" / "evidence.json")
    evidence["plan"]["nodes"][0] = {**evidence["plan"]["nodes"][0], "executor": "strands", "status": "paused-limit"}
    assert validate_schema("evidence-pack", evidence).issues == []
    assert reference_validators()["evidence-pack"].is_valid(evidence)


# Owner, 2026-12-23 (D-63): a pinned run (D-28) names its pin instead of a route; exactly one of the two
PINNED = {"alias": "harness/critic", "pin": "harness/pin/anthropic/claude-fable-5-2"}


@pytest.mark.parametrize(
    "pin", ["harness/pin/anthropic/claude-fable-5-2", "harness/pin/eu.anthropic.claude-opus-5-5-v1:0"]
)
def test_a_pinned_run_names_its_pin_and_no_route(pin: str) -> None:
    run = {**AGENT_RUN, "model": {**PINNED, "pin": pin}}
    assert validate_schema("run-record", run).issues == []
    assert reference_validators()["run-record"].is_valid(run)


@pytest.mark.parametrize(
    "model",
    [
        {**PINNED, "route": "harness/reasoning"},
        {"alias": "harness/critic"},
        {**PINNED, "pin": "harness/critic"},
        {**PINNED, "pin": "harness/pin/"},
        {**PINNED, "pin": "harness/pin/Claude"},
    ],
)
def test_a_run_names_exactly_one_of_route_and_a_well_formed_pin(model: dict[str, str]) -> None:
    run = {**AGENT_RUN, "model": model}
    assert not validate_schema("run-record", run).ok
    assert not reference_validators()["run-record"].is_valid(run)


# D-70 (carried REQ-OBS-001): a plan holds its change's trace ID, 32 lowercase hex and not all zero; optional (D-45)
def _plan(**top: Any) -> dict[str, Any]:
    from sdlc_core.load import read_data

    plan: dict[str, Any] = read_data(DATA / "examples" / "plan.json")
    return {**plan, **top}


def test_a_plan_holds_its_changes_trace_id_and_a_plan_without_one_stays_valid() -> None:
    for plan in (_plan(trace={"traceId": "4bf92f3577b34da6a3ce929d0e0e4736"}), _plan()):
        assert validate_schema("harness-plan", plan).issues == []
        assert reference_validators()["harness-plan"].is_valid(plan)


@pytest.mark.parametrize(
    "trace",
    [
        {"traceId": "0" * 32},
        {"traceId": "4BF92F3577B34DA6A3CE929D0E0E4736"},
        {"traceId": "4bf92f3577b34da6a3ce929d0e0e473"},
        {},
        {"traceId": "4bf92f3577b34da6a3ce929d0e0e4736", "spanId": "00f067aa0ba902b7"},
    ],
)
def test_a_plans_trace_id_is_32_lowercase_hex_not_all_zero_and_nothing_else(trace: dict[str, str]) -> None:
    plan = _plan(trace=trace)
    assert not validate_schema("harness-plan", plan).ok
    assert not reference_validators()["harness-plan"].is_valid(plan)


# D-71: a JVM repository names its JDK and its build tool; absent, its nodes run on Temurin 21 with Maven
def _platform(**repo: Any) -> dict[str, Any]:
    from sdlc_core.load import read_data

    platform: dict[str, Any] = read_data(DATA / "extra" / "platform" / "maximal.json")
    platform["repos"][0] = {**platform["repos"][0], **repo}
    return platform


@pytest.mark.parametrize(
    ("stacks", "java"),
    [
        (["java"], {"version": 21}),
        (["kotlin"], {"version": 17, "build": "gradle"}),
        (["java", "react"], {"version": 25, "build": "maven"}),
    ],
)
def test_a_jvm_repository_names_its_jdk_and_build_tool(stacks: list[str], java: dict[str, Any]) -> None:
    platform = _platform(stacks=stacks, toolchains={"java": java})
    assert validate_schema("platform", platform).issues == []
    assert reference_validators()["platform"].is_valid(platform)


@pytest.mark.parametrize(
    ("stacks", "toolchains"),
    [
        (["java"], {"java": {"version": 11}}),
        (["java"], {"java": {"version": "21"}}),
        (["java"], {"java": {"build": "maven"}}),
        (["java"], {"java": {"version": 21, "build": "ant"}}),
        (["java"], {"java": {"version": 21, "vendor": "zulu"}}),
        (["java"], {}),
        (["java"], {"dotnet": {"version": 8}}),
        (["react"], {"java": {"version": 21}}),
    ],
)
def test_a_toolchain_outside_the_pinned_choices_or_on_a_repository_without_a_jvm_stack_is_refused(
    stacks: list[str], toolchains: dict[str, Any]
) -> None:
    platform = _platform(stacks=stacks, toolchains=toolchains)
    assert not validate_schema("platform", platform).ok
    assert not reference_validators()["platform"].is_valid(platform)


# ADR-0014 (D-95): a run's operation keys (REQ-RUN-015), each written before its call goes out, its result after
OPERATIONS: list[dict[str, Any]] = [
    {
        "key": "push:feature/CHG-0001--N05-java:" + "3f" * 20,
        "tool": "push",
        "at": "2026-12-30T10:02:11.000Z",
        "result": {"ref": "feature/CHG-0001--N05-java", "sha": "3f" * 20},
    },
    {
        "key": "pr_open:feature/CHG-0001--N05-java:feature/CHG-0001--p5-build",
        "tool": "pr_open",
        "at": "2026-12-30T10:02:15.000Z",
        "result": {"number": 42, "url": "https://github.com/acme/accounts/pull/42"},
    },
    {"key": "merge_request:42:" + "3f" * 20, "tool": "merge_request", "at": "2026-12-30T10:09:00.000Z"},
]


def test_a_run_record_holds_its_operation_keys_with_or_without_a_result() -> None:
    run = {**AGENT_RUN, "operations": OPERATIONS}
    assert validate_schema("run-record", run).issues == []
    assert reference_validators()["run-record"].is_valid(run)


@pytest.mark.parametrize(
    "operation",
    [
        {k: v for k, v in OPERATIONS[0].items() if k != "key"},
        {**OPERATIONS[0], "key": ""},
        {**OPERATIONS[0], "key": "k" * 513},
        {**OPERATIONS[0], "tool": "commit"},
        {**OPERATIONS[0], "at": "yesterday"},
        {**OPERATIONS[0], "result": {}},
        {**OPERATIONS[0], "result": {"sha": "3F" * 20}},
        {**OPERATIONS[1], "result": {"number": 0}},
        {**OPERATIONS[1], "result": {"url": "not a url"}},
        {**OPERATIONS[1], "result": {"body": "the PR text"}},
        {**OPERATIONS[0], "args": {"branch": "main"}},
        {**OPERATIONS[0], "key": OPERATIONS[1]["key"]},
        {**OPERATIONS[1], "key": "push:feature/CHG-0001--N05-java:" + "3f" * 20},
        {**OPERATIONS[2], "key": "merge:42"},
        {**OPERATIONS[0], "result": {"ref": "feature/CHG-0001--N05-java"}},
        {**OPERATIONS[1], "result": {"url": "https://github.com/acme/accounts/pull/42"}},
        {**OPERATIONS[2], "result": {"number": 42}},
    ],
)
def test_a_run_records_operations_are_refused_when_malformed(operation: dict[str, Any]) -> None:
    run = {**AGENT_RUN, "operations": [operation]}
    assert not validate_schema("run-record", run).ok
    assert not reference_validators()["run-record"].is_valid(run)


# ADR-0014 (D-97): a run, and its plan node, waiting for a person's answer (SDD §6.1 5a)
def test_a_run_waiting_for_a_persons_answer_is_paused_ask_with_no_paused_reason() -> None:
    run = {**AGENT_RUN, "status": "paused-ask"}
    assert validate_schema("run-record", run).issues == []
    assert reference_validators()["run-record"].is_valid(run)
    refused = {**run, "pausedReason": "turn-limit"}
    assert not validate_schema("run-record", refused).ok
    assert not reference_validators()["run-record"].is_valid(refused)


def test_a_plan_node_waiting_for_a_persons_answer_keeps_its_claim() -> None:
    claim = {"runId": "run-m3k2x", "executor": "strands", "leaseUntil": "2026-12-30T11:00:00.000Z"}
    plan = _plan_with(status="paused-ask", claim=claim)
    assert validate_schema("harness-plan", plan).issues == []
    assert reference_validators()["harness-plan"].is_valid(plan)
    refused = _plan_with(status="paused-ask", pausedReason="turn-limit")
    assert not validate_schema("harness-plan", refused).ok
    assert not reference_validators()["harness-plan"].is_valid(refused)


def test_an_evidence_packs_plan_node_may_be_paused_ask() -> None:
    from sdlc_core.load import read_data

    evidence = read_data(DATA / "examples" / "evidence.json")
    evidence["plan"]["nodes"][0] = {**evidence["plan"]["nodes"][0], "executor": "strands", "status": "paused-ask"}
    assert validate_schema("evidence-pack", evidence).issues == []
    assert reference_validators()["evidence-pack"].is_valid(evidence)


def test_an_operation_key_may_be_512_characters() -> None:
    key = "push:" + "b" * 507
    run = {**AGENT_RUN, "operations": [{**OPERATIONS[0], "key": key}]}
    assert len(key) == 512
    assert validate_schema("run-record", run).ok
    assert reference_validators()["run-record"].is_valid(run)


# ADR-0014 (D-94): the run's running time, the sum of its segments, which the lease cap reads
@pytest.mark.parametrize(("value", "ok"), [(0, True), (5_400_000, True), (-1, False), (1.5, False), ("60000", False)])
def test_a_run_record_keeps_its_running_time(value: Any, ok: bool) -> None:
    run = {**AGENT_RUN, "runningMs": value}
    assert validate_schema("run-record", run).ok is ok
    assert reference_validators()["run-record"].is_valid(run) is ok
