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
# Schemas that are new here, tested in test_governance_schemas.py: register version 2 replaces the
# carried version 1 under the same name (D-45), build hosts is new (SDD §6.5).
NEW = ["build-hosts", "model-register"]
PORTED_EXAMPLES = {file: schema for file, schema in EXAMPLES.items() if schema not in NOT_PORTED}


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
