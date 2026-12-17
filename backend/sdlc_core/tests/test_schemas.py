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
# New here, tested in test_governance_schemas.py: build hosts (SDD §6.5). The register keeps its name
# at version 2 (D-45); the oracle derives its reference from version 1.
NEW = ["build-hosts"]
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
