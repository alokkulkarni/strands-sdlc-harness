"""The differential oracle: the carried JSON Schemas as the reference, and a corpus of variants.

The Pydantic models must accept exactly what the reference accepts. The reference is jsonschema
over `data/schemas/`, made to behave as sdlc-harness's Ajv does (JS regex semantics, ajv-formats),
with the deviations below applied in memory. Each deviation names the decision behind it.
"""

import copy
import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
from sdlc_core.formats import is_date, is_date_time, is_uri
from sdlc_core.load import read_data

DATA = Path(__file__).parent / "data"
REPO = Path(__file__).parents[3]

# Example file (specs/examples) → schema, as sdlc-harness's schemas.test.ts maps them.
EXAMPLES: dict[str, str] = {
    "artifact-frontmatter.yaml": "artifact-frontmatter",
    "config.yaml": "harness-config",
    "conformance.json": "conformance-register",
    "evidence.json": "evidence-pack",
    "feature.json": "feature",
    "harness.workspace.yaml": "workspace-manifest",
    "intent-acceptance.json": "intent-acceptance",
    "mcp-access.yaml": "mcp-access",
    "mcp-registry.yaml": "mcp-registry",
    "models.yaml": "model-register",
    "plan.json": "harness-plan",
    "platform.yaml": "platform",
    "plugin-sdlc-core.yaml": "plugin-definition",
    "profile-regulated.yaml": "profile",
    "release.json": "release-record",
    "rule-register.json": "rule-register",
    "run.json": "run-record",
    "spec-freeze.json": "spec-freeze",
    "squad.yaml": "squad",
    "state-lock.json": "state-lock",
    "traceability.json": "traceability",
    "verdict.json": "gate-verdict",
}

# Carried fixture files that validate against a schema.
FIXTURES: dict[str, str] = {
    "fixtures/sample-platform/.harness/config.yaml": "harness-config",
    "fixtures/sample-legacy-cobol/.harness/re/rules/register.json": "rule-register",
    "fixtures/mcp-gateway/governance/mcp-registry.yaml": "mcp-registry",
    "fixtures/mcp-gateway/governance/mcp-access.yaml": "mcp-access",
    "fixtures/mcp-gateway/platform.yaml": "platform",
    "fixtures/sample-platform/platform.yaml": "platform",
    "fixtures/mcp-gateway/squads/accounts.yaml": "squad",
    "fixtures/mcp-gateway/squads/cards.yaml": "squad",
    "fixtures/sample-platform/squads/accounts.yaml": "squad",
    "fixtures/sample-platform/squads/cards.yaml": "squad",
}

# Not ported: plugin-definition (plugins are not carried, SDD §16); model-register is replaced by
# version 2 (D-41, D-45), which has its own tests.
NOT_PORTED = {"plugin-definition", "model-register"}


def _add_smart_profile(node: Any) -> None:
    """ADR-0011 and D-45: the `smart` profile is an addition to the profile enum."""
    if isinstance(node, dict):
        if node.get("enum") == ["lite", "regulated"]:
            node["enum"] = ["lite", "regulated", "smart"]
        for value in node.values():
            _add_smart_profile(value)
    elif isinstance(node, list):
        for value in node:
            _add_smart_profile(value)


DEVIATIONS: list[Callable[[Any], None]] = [_add_smart_profile]


def reference_schemas() -> dict[str, dict[str, Any]]:
    """The carried schemas by name, with the deviations applied."""
    schemas: dict[str, dict[str, Any]] = {}
    for path in sorted((DATA / "schemas").glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        for deviate in DEVIATIONS:
            deviate(schema)
        schemas[path.name.removesuffix(".schema.json")] = schema
    return schemas


_UNESCAPED_DOLLAR = re.compile(r"(?<!\\)\$")


def js_regex(pattern: str) -> re.Pattern[str]:
    """Compiles an ECMAScript pattern (no flags) with the same meaning in Python."""
    translated = _UNESCAPED_DOLLAR.sub(r"(?!(?s:.))", pattern).replace(r"\d", "[0-9]")
    return re.compile(translated)


def _js_pattern(validator: Any, pattern: str, instance: Any, schema: Any) -> Iterator[ValidationError]:
    if validator.is_type(instance, "string") and not js_regex(pattern).search(instance):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


_FORMATS = FormatChecker(formats=())
for _name, _check in (("date", is_date), ("date-time", is_date_time), ("uri", is_uri)):
    # A format applies to strings only (JSON Schema 2020-12 §7.1).
    _FORMATS.checks(_name)(lambda value, check=_check: not isinstance(value, str) or check(value))

_Reference = validators.extend(Draft202012Validator, {"pattern": _js_pattern})


def reference_validators() -> dict[str, Any]:
    """A validator per schema; the schemas `$ref` each other by `$id`."""
    schemas = reference_schemas()
    registry: Registry[Any] = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema, default_specification=DRAFT202012))
        for schema in schemas.values()
    )
    return {
        name: _Reference(schema, registry=registry, format_checker=_FORMATS)
        for name, schema in schemas.items()
    }


def _enum_groups(schema: Any) -> list[list[Any]]:
    groups: list[list[Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("enum"), list):
                groups.append(node["enum"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(schema)
    return groups


def _nodes(doc: Any, path: tuple[Any, ...] = ()) -> Iterator[tuple[tuple[Any, ...], Any]]:
    yield path, doc
    if isinstance(doc, dict):
        for key, value in doc.items():
            yield from _nodes(value, (*path, key))
    elif isinstance(doc, list):
        for index, value in enumerate(doc):
            yield from _nodes(value, (*path, index))


def _replace(doc: Any, path: tuple[Any, ...], value: Any) -> Any:
    if not path:
        return value
    result = copy.deepcopy(doc)
    parent = result
    for step in path[:-1]:
        parent = parent[step]
    parent[path[-1]] = value
    return result


def _drop(doc: Any, path: tuple[Any, ...]) -> Any:
    result = copy.deepcopy(doc)
    parent = result
    for step in path[:-1]:
        parent = parent[step]
    del parent[path[-1]]
    return result


_WRONG_VALUES: list[Any] = [None, True, 1, 1.5, -1, 0, "zz-invalid", "", [], {}]


def variants(doc: Any, schema: Any) -> Iterator[tuple[str, Any]]:
    """The document, then one-change variants of it, each labelled `path:change`."""
    enums = _enum_groups(schema)
    yield "original", doc
    for path, value in _nodes(doc):
        where = "/" + "/".join(str(step) for step in path)
        if path:
            if isinstance(_get(doc, path[:-1]), dict):
                yield f"{where}:drop", _drop(doc, path)
            for wrong in _WRONG_VALUES:
                yield f"{where}:={json.dumps(wrong)}", _replace(doc, path, wrong)
        if isinstance(value, str):
            yield f"{where}:+newline", _replace(doc, path, value + "\n")
            for group in enums:
                if value in group:
                    for other in group:
                        if other != value:
                            yield f"{where}:={json.dumps(other)}", _replace(doc, path, other)
        elif isinstance(value, int) and not isinstance(value, bool):
            yield f"{where}:+1", _replace(doc, path, value + 1)
            yield f"{where}:=float", _replace(doc, path, float(value))
        elif isinstance(value, dict):
            yield f"{where}:+unknown", _replace(doc, path, {**value, "zzUnknown": 1})
            if value:
                first = next(iter(value.values()))
                yield f"{where}:+bad-key", _replace(doc, path, {**value, "Bad Key!": first})
                yield f"{where}:+copied-key", _replace(doc, path, {**value, "zz-copy": first})
        elif isinstance(value, list) and value:
            yield f"{where}:+duplicate", _replace(doc, path, [*value, value[0]])
            yield f"{where}:first-only", _replace(doc, path, value[:1])


def _get(doc: Any, path: tuple[Any, ...]) -> Any:
    for step in path:
        doc = doc[step]
    return doc


def corpus() -> Iterator[tuple[str, str, Any]]:
    """(schema, source, document) for every carried document: examples, fixtures, negatives."""
    for file, schema in EXAMPLES.items():
        yield schema, f"examples/{file}", read_data(DATA / "examples" / file)
    for file, schema in FIXTURES.items():
        yield schema, file, read_data(REPO / file)
    for directory in sorted((DATA / "negative").iterdir()):
        for case in sorted(directory.iterdir()):
            yield directory.name, f"negative/{directory.name}/{case.name}", read_data(case)["data"]
