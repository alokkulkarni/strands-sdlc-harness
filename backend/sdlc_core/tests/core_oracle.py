"""The differential oracle: the carried JSON Schemas as the reference, and a corpus of variants.

The Pydantic models must accept exactly what the reference accepts. The reference is jsonschema
over `data/schemas/`, made to behave as sdlc-harness's Ajv does (JS regex semantics, ajv-formats),
with the deviations below applied in memory. Each deviation names the decision behind it.
"""

import copy
import json
import math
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

# Not ported: plugin-definition (plugins are not carried, SDD §16).
NOT_PORTED = {"plugin-definition"}

# Documents written here for schemas that changed: the register at version 2 (D-45), the run record at version 2
# (D-52).
NEW_EXAMPLES: dict[str, str] = {"governance/models.yaml": "model-register", "runs/run.json": "run-record"}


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


ROUTES = ["harness/fast", "harness/policy-classifier", "harness/reasoning", "harness/coding", "harness/bounded"]


def _register_version_2(schema: Any) -> None:
    """D-41, D-45: the register becomes version 2; each alias's bindings are one `strands` binding that
    names a task route (SDD §12). `defaults` and `governance` stay as in version 1."""
    if schema.get("$id", "").endswith("/model-register.schema.json"):
        schema["properties"]["version"] = {"const": 2}
        schema["$defs"]["alias"]["properties"]["bindings"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["strands"],
            "properties": {
                "strands": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["route"],
                    "properties": {"route": {"enum": ROUTES}},
                }
            },
        }
        for name in ("binding", "claudeBinding", "cloudBinding"):
            del schema["$defs"][name]


def _add_abandonment(schema: Any) -> None:
    """ADR-0012: an abandoned change's index entry records who, why and when (carried SH-02 §6), an addition that
    keeps every existing entry valid (REQ-STA-004)."""
    if schema.get("$id", "").endswith("/feature.schema.json"):
        schema["properties"]["abandonment"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["by", "reason", "at"],
            "properties": {
                "by": {"type": "string"},
                "reason": {"type": "string", "minLength": 1, "maxLength": 200},
                "at": {"type": "string", "format": "date-time"},
            },
        }


EXECUTORS = ["claude-code", "claude-code-headless", "copilot-ide", "copilot-cli", "copilot-cloud", "macos-host"]
RUN_STATUSES = ["running", "succeeded", "released", "expired", "failed", "aborted", "paused-budget"]


def _run_record_version_2(schema: Any) -> None:
    """D-52, owner (2026-12-17): the run record becomes version 2, a node run's fields that the plan write fills
    (carried SH-10 §9.2, SH-02 §2): written at claim, complete, release and a claim after an expired lease. The run
    ID is one path segment (the record's file name). M06 adds its agent runs, models, tokens and cost (spec PR #22)."""
    if schema.get("$id", "").endswith("/run-record.schema.json"):
        schema["required"] = ["schemaVersion", "runId", "changeId", "node", "agent", "attempt", "status", "startedAt"]
        schema["properties"] = {
            "schemaVersion": {"const": 2},
            "runId": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"},
            "changeId": {"type": "string", "pattern": "^CHG-[0-9]{4,}$"},
            "node": {"type": "string"},
            "agent": {"type": "string"},
            "attempt": {"type": "integer", "minimum": 1},
            "status": {"enum": RUN_STATUSES},
            "startedAt": {"type": "string", "format": "date-time"},
            "endedAt": {"type": "string", "format": "date-time"},
            "durationMs": {"type": "integer", "minimum": 0},
            "profile": {"enum": ["lite", "regulated", "smart"]},
            "executor": {"enum": EXECUTORS},
        }


def _grant_ask(schema: Any) -> None:
    """D-59, owner (2026-12-22, 2026-12-23): a grant's `ask` names more of its tools to reach policy step 4 (SDD
    §9.4, carried SH-13 §3), whose writes always reach it: a list of names, or `all`."""
    if schema.get("$id", "").endswith("/mcp-access.schema.json"):
        grant = schema.get("$defs", {}).get("grant") or schema["properties"]["grants"]["items"]
        grant["properties"]["ask"] = {
            "oneOf": [
                {"type": "array", "minItems": 1, "items": {"type": "string"}},
                {"const": "all"},
            ]
        }


def _add_strands_executor(node: Any) -> None:
    """ADR-0013 (D-61): M06's Strands worker is an executor, an addition to every executor enum (D-45)."""
    if isinstance(node, dict):
        enum = node.get("enum")
        if isinstance(enum, list) and "macos-host" in enum and "strands" not in enum:
            node["enum"] = [*enum, "strands"]
        for value in node.values():
            _add_strands_executor(value)
    elif isinstance(node, list):
        for value in node:
            _add_strands_executor(value)


LIMITS = {"type": "integer", "minimum": 1}
PAUSED_REASONS = ["turn-limit", "tool-call-limit"]


def _paused_reason_only_when_paused_at_a_limit(target: dict[str, Any]) -> None:
    """D-56: a run or node paused at a limit says which one; nothing else carries a paused reason."""
    target["properties"]["pausedReason"] = {"enum": PAUSED_REASONS}
    target.setdefault("allOf", []).append(
        {
            "if": {"required": ["status"], "properties": {"status": {"const": "paused-limit"}}},
            "then": {"required": ["pausedReason"]},
            "else": {"not": {"required": ["pausedReason"]}},
        }
    )


def _agent_version_2(schema: Any) -> None:
    """ADR-0013 (D-42, D-45, D-62): an agent definition at schema version 2 drops `isolation` and `executors` and
    sets its turn and tool-call limits (D-56, REQ-RUN-017). A file without `schemaVersion: 2` is refused."""
    if schema.get("$id", "").endswith("/agent-definition.schema.json"):
        for name in ("isolation", "executors"):
            del schema["properties"][name]
        schema["properties"]["schemaVersion"] = {"const": 2}
        schema["properties"]["limits"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["maxTurns", "maxToolCalls"],
            "properties": {"maxTurns": LIMITS, "maxToolCalls": LIMITS},
        }
        schema["required"] = ["schemaVersion", *schema["required"], "limits"]


RUN_ROUTES = [*ROUTES, "harness/economy"]
HEX = {40: "^[0-9a-f]{40}$", 64: "^[0-9a-f]{64}$", 32: "^[0-9a-f]{32}$", 16: "^[0-9a-f]{16}$"}
TOKENS = {"type": "integer", "minimum": 0}
USD = {"type": "number", "minimum": 0}


def _run_record_m06(schema: Any) -> None:
    """ADR-0013 (D-63): M06's worker adds the agent run's fields to the version 2 run record (SDD §8, §12), all
    optional, so every version 2 record stays valid (D-45): the alias and the route it ran on (D-55), each served
    model with its calls, tokens and cost, the runtime's tally, the definitions commit, the Strands version, the
    policy bundle, the trace and span IDs, and `paused-limit` with its reason (D-56)."""
    if schema.get("$id", "").endswith("/run-record.schema.json"):
        props = schema["properties"]
        props["status"] = {"enum": [*RUN_STATUSES, "paused-limit"]}
        # A pinned run (D-28) names its pin instead of a route (owner, 2026-12-23): exactly one of the two.
        props["model"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["alias"],
            "properties": {
                "alias": {"type": "string", "pattern": "^harness/[a-z][a-z0-9-]+$"},
                "route": {"enum": RUN_ROUTES},
                "pin": {"type": "string", "pattern": "^harness/pin/[a-z0-9][a-z0-9._:/-]*$"},
            },
            "oneOf": [{"required": ["route"]}, {"required": ["pin"]}],
        }
        props["served"] = {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["provider", "model", "calls", "inputTokens", "outputTokens", "costUsd"],
                "properties": {
                    "provider": {"type": "string", "minLength": 1},
                    "model": {"type": "string", "minLength": 1},
                    "calls": LIMITS,
                    "inputTokens": TOKENS,
                    "outputTokens": TOKENS,
                    "cacheReadTokens": TOKENS,
                    "costUsd": USD,
                },
            },
        }
        props["spend"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["costUsd", "source"],
            "properties": {"costUsd": USD, "source": {"const": "tally"}},
        }
        props["definitionsCommit"] = {"type": "string", "pattern": HEX[40]}
        props["strandsVersion"] = {"type": "string", "pattern": r"^[0-9]+\.[0-9]+\.[0-9]+$"}
        props["policyBundle"] = {"type": "string", "pattern": HEX[64]}
        props["traceId"] = {"type": "string", "pattern": HEX[32]}
        props["spanId"] = {"type": "string", "pattern": HEX[16]}
        schema["additionalProperties"] = False
        _paused_reason_only_when_paused_at_a_limit(schema)


def _plan_node_limits(schema: Any) -> None:
    """ADR-0013 (D-63): a plan node can pause at a limit (D-56) and carries the limits a person raised to resume
    it (REQ-RUN-017), each overriding its agent's; additions that keep every plan valid (D-45)."""
    if schema.get("$id", "").endswith("/harness-plan.schema.json"):
        node = schema["$defs"]["node"]
        node["properties"]["status"]["enum"] = [*node["properties"]["status"]["enum"], "paused-limit"]
        node["properties"]["limits"] = {
            "type": "object",
            "additionalProperties": False,
            "minProperties": 1,
            "properties": {"maxTurns": LIMITS, "maxToolCalls": LIMITS},
        }
        _paused_reason_only_when_paused_at_a_limit(node)


def _evidence_node_paused_at_a_limit(schema: Any) -> None:
    """ADR-0013 (D-63): the evidence pack copies a plan node's status, so a node paused at a limit can appear in it."""
    if schema.get("$id", "").endswith("/evidence-pack.schema.json"):
        status = schema["properties"]["plan"]["properties"]["nodes"]["items"]["properties"]["status"]
        status["enum"] = [*status["enum"], "paused-limit"]


# D-55 and the owner's confirmation of its readings (D-64): the aliases that never step down, by name and by route.
NEVER_STEP_DOWN = [
    "harness/critic",
    "harness/validator",
    "harness/security",
    "harness/policy-classifier",
    "harness/orchestrator",
    "harness/release",
]
CHEAPEST_ROUTES = ["harness/fast", "harness/bounded", "harness/policy-classifier"]
NO_STEP_DOWN = {"not": {"required": ["stepDown"], "properties": {"stepDown": {"const": True}}}}


def _register_step_down(schema: Any) -> None:
    """D-55: an alias opts in to the economy step-down with `bindings.strands.stepDown: true`, refused on every
    alias that never steps down; an addition that keeps every version 2 register valid (D-45)."""
    if schema.get("$id", "").endswith("/model-register.schema.json"):
        alias = schema["$defs"]["alias"]
        strands = alias["properties"]["bindings"]["properties"]["strands"]
        strands["properties"]["stepDown"] = {"type": "boolean"}
        alias.setdefault("allOf", []).append(
            {
                "if": {
                    "properties": {
                        "bindings": {"properties": {"strands": {"properties": {"route": {"enum": CHEAPEST_ROUTES}}}}}
                    }
                },
                "then": {"properties": {"bindings": {"properties": {"strands": NO_STEP_DOWN}}}},
            }
        )
        aliases = schema["properties"]["aliases"]
        # `additionalProperties` covers only names `properties` does not list, so each keeps the alias schema.
        aliases["properties"] = {
            name: {
                "allOf": [
                    {"$ref": "#/$defs/alias"},
                    {"properties": {"bindings": {"properties": {"strands": NO_STEP_DOWN}}}},
                ]
            }
            for name in NEVER_STEP_DOWN
        }


TRACE_ID = {"type": "string", "pattern": HEX[32], "not": {"const": "0" * 32}}


def _plan_trace(schema: Any) -> None:
    """D-70 (carried REQ-OBS-001): a plan holds its change's trace, `trace.traceId`, minted by `plan create` and never
    changed; optional, so every plan written before it stays valid (D-45)."""
    if schema.get("$id", "").endswith("/harness-plan.schema.json"):
        schema["properties"]["trace"] = {
            "type": "object",
            "additionalProperties": False,
            "required": ["traceId"],
            "properties": {"traceId": TRACE_ID},
        }


JAVA_VERSIONS = [17, 21, 25]
JVM_STACKS = ["java", "kotlin"]


def _repo_toolchains(schema: Any) -> None:
    """D-71: a repository names the toolchain its nodes run with, `toolchains.java` (the JDK and Maven or Gradle) for
    the JVM stacks, java and kotlin; optional, so every platform file stays valid (D-45). Absent, a node runs on the
    image's default, Temurin 21 with Maven."""
    if schema.get("$id", "").endswith("/platform.schema.json"):
        repo = schema["properties"]["repos"]["items"]
        repo["properties"]["toolchains"] = {
            "type": "object",
            "additionalProperties": False,
            "minProperties": 1,
            "properties": {
                "java": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["version"],
                    "properties": {"version": {"enum": JAVA_VERSIONS}, "build": {"enum": ["maven", "gradle"]}},
                }
            },
        }
        repo.setdefault("allOf", []).append(
            {
                "if": {"required": ["toolchains"], "properties": {"toolchains": {"required": ["java"]}}},
                "then": {"properties": {"stacks": {"contains": {"enum": JVM_STACKS}}}},
            }
        )


OPERATION_TOOLS = ["push", "pr_open", "merge_request"]
OPERATION_RESULTS = {"push": "sha", "pr_open": "number", "merge_request": "sha"}


def _run_record_m07(schema: Any) -> None:
    """ADR-0014 (D-95, D-97): M07's worker adds a run's operation keys (REQ-RUN-015), each written before its call goes
    out and given its result after, its running time (D-94), and `paused-ask`, a run waiting for a person's answer
    (SDD §6.1 5a); additions that keep every version 2 record valid (D-45)."""
    if schema.get("$id", "").endswith("/run-record.schema.json"):
        props = schema["properties"]
        props["status"] = {"enum": [*props["status"]["enum"], "paused-ask"]}
        props["operations"] = {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["key", "tool", "at"],
                "properties": {
                    "key": {"type": "string", "minLength": 1, "maxLength": 512},
                    "tool": {"enum": OPERATION_TOOLS},
                    "at": {"type": "string", "format": "date-time"},
                    "result": {
                        "type": "object",
                        "additionalProperties": False,
                        "minProperties": 1,
                        "properties": {
                            "ref": {"type": "string", "minLength": 1},
                            "sha": {"type": "string", "pattern": HEX[40]},
                            "number": LIMITS,
                            "url": {"type": "string", "format": "uri"},
                        },
                    },
                },
                # D-95 (review): each tool's key starts with its name, and a result names what the call returned.
                "allOf": [
                    {
                        "if": {"required": ["tool"], "properties": {"tool": {"const": tool}}},
                        "then": {"properties": {"key": {"pattern": f"^{tool}:"}, "result": {"required": [field]}}},
                    }
                    for tool, field in OPERATION_RESULTS.items()
                ],
            },
        }
        props["runningMs"] = {"type": "integer", "minimum": 0}


def _plan_node_paused_ask(schema: Any) -> None:
    """ADR-0014 (D-97): a plan node whose run waits for a person's answer is `paused-ask`: it keeps its claim and takes
    no run slot; an addition that keeps every plan valid (D-45)."""
    if schema.get("$id", "").endswith("/harness-plan.schema.json"):
        status = schema["$defs"]["node"]["properties"]["status"]
        status["enum"] = [*status["enum"], "paused-ask"]


def _evidence_node_paused_ask(schema: Any) -> None:
    """ADR-0014 (D-97): the evidence pack copies a plan node's status, so a `paused-ask` node can appear in it."""
    if schema.get("$id", "").endswith("/evidence-pack.schema.json"):
        status = schema["properties"]["plan"]["properties"]["nodes"]["items"]["properties"]["status"]
        status["enum"] = [*status["enum"], "paused-ask"]


DEVIATIONS: list[Callable[[Any], None]] = [
    _add_smart_profile,
    _register_version_2,
    _add_abandonment,
    _run_record_version_2,
    _grant_ask,
    _add_strands_executor,
    _agent_version_2,
    _run_record_m06,
    _plan_node_limits,
    _evidence_node_paused_at_a_limit,
    _register_step_down,
    _plan_trace,
    _repo_toolchains,
    _run_record_m07,
    _plan_node_paused_ask,
    _evidence_node_paused_ask,
]


def reference_schemas() -> dict[str, dict[str, Any]]:
    """The carried schemas by name, with the deviations applied."""
    schemas: dict[str, dict[str, Any]] = {}
    for path in sorted((DATA / "schemas").glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        for deviate in DEVIATIONS:
            deviate(schema)
        schemas[path.name.removesuffix(".schema.json")] = schema
    return schemas


_JS_SPACE = "\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
# Outside a class: ECMAScript's meaning of each part in Python. Inside a class, only the escapes.
_JS_TOKENS = {"$": r"(?!(?s:.))", ".": "[^\n\r\u2028\u2029]"}
_JS_ESCAPES = {r"\d": "0-9", r"\s": _JS_SPACE}
_JS_NEGATED = {r"\D": "0-9", r"\S": _JS_SPACE}


def js_regex(pattern: str) -> re.Pattern[str]:
    """Compiles an ECMAScript pattern (no flags) with the same meaning in Python.

    The carried patterns use `$`, `.`, `\\d`, `\\s` and `\\S`, which differ: Python's `$` matches before
    a final newline, its `.` matches `\\r`, and its whitespace is not ECMAScript's.
    """
    out: list[str] = []
    in_class, index = False, 0
    while index < len(pattern):
        part = pattern[index : index + 2] if pattern[index] == "\\" else pattern[index]
        index += len(part)
        if part in _JS_ESCAPES:
            out.append(_JS_ESCAPES[part] if in_class else f"[{_JS_ESCAPES[part]}]")
        elif part in _JS_NEGATED:
            assert not in_class, f"negated class escape inside a class: {pattern}"
            out.append(f"[^{_JS_NEGATED[part]}]")
        elif not in_class and part in _JS_TOKENS:
            out.append(_JS_TOKENS[part])
        else:
            in_class = (in_class or part == "[") and part != "]"
            out.append(part)
    return re.compile("".join(out))


def _js_pattern(validator: Any, pattern: str, instance: Any, schema: Any) -> Iterator[ValidationError]:
    if validator.is_type(instance, "string") and not js_regex(pattern).search(instance):
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


_FORMATS = FormatChecker(formats=())
for _name, _check in (("date", is_date), ("date-time", is_date_time), ("uri", is_uri)):
    # A format applies to strings only (JSON Schema 2020-12 §7.1).
    _FORMATS.checks(_name)(lambda value, check=_check: not isinstance(value, str) or check(value))


def _finite_number(checker: Any, instance: Any) -> bool:
    # Ajv in strict mode (strictNumbers) refuses NaN and the infinities as numbers.
    return Draft202012Validator.TYPE_CHECKER.is_type(instance, "number") and math.isfinite(instance)


_Reference = validators.extend(
    Draft202012Validator,
    {"pattern": _js_pattern},
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("number", _finite_number),
)


def reference_validators() -> dict[str, Any]:
    """A validator per schema; the schemas `$ref` each other by `$id`."""
    schemas = reference_schemas()
    registry: Registry[Any] = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema, default_specification=DRAFT202012))
        for schema in schemas.values()
    )
    return {name: _Reference(schema, registry=registry, format_checker=_FORMATS) for name, schema in schemas.items()}


def _enum_groups(schema: Any) -> list[list[Any]]:
    """The enums of a schema, including those it reaches by `$ref` into another schema (gate IDs)."""
    by_id = {other["$id"]: other for other in reference_schemas().values()}
    groups: list[list[Any]] = []

    def walk(node: Any, seen: frozenset[str]) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("enum"), list):
                groups.append(node["enum"])
            ref = node.get("$ref")
            if isinstance(ref, str) and not ref.startswith("#") and ref not in seen:
                document, _, pointer = ref.partition("#")
                target = by_id[document]
                for step in filter(None, pointer.split("/")):
                    target = target[step]
                walk(target, seen | {ref})
            for value in node.values():
                walk(value, seen)
        elif isinstance(node, list):
            for value in node:
                walk(value, seen)

    walk(schema, frozenset())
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


_WRONG_VALUES: list[Any] = [None, True, 1, 1.5, -1, 0, math.nan, math.inf, -math.inf, "zz-invalid", "", [], {}]
# Characters on which ECMAScript, Python and Rust regexes disagree: line terminators and spaces.
_SUFFIXES = {"newline": "\n", "cr": "\r", "nel": "\u0085", "bom": "\ufeff"}


def variants(doc: Any, schema: Any) -> Iterator[tuple[str, Any]]:
    """The document, then one-change variants of it, each labelled `path:change`."""
    enums = _enum_groups(schema)
    yield "original", doc
    for path, value in _nodes(doc):
        where = "/" + "/".join(str(step) for step in path)
        if path and isinstance(_get(doc, path[:-1]), dict):
            yield f"{where}:drop", _drop(doc, path)
        for wrong in _WRONG_VALUES:
            yield f"{where}:={json.dumps(wrong)}", _replace(doc, path, wrong)
        if isinstance(value, str):
            for label, suffix in _SUFFIXES.items():
                yield f"{where}:+{label}", _replace(doc, path, value + suffix)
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
            if isinstance(value[0], dict):
                # The first item with the keys of a sibling: what a `oneOf` over exclusive keys refuses.
                # One variant per new set of keys a sibling brings.
                seen: set[frozenset[str]] = set()
                for index, sibling in enumerate(value[1:], start=1):
                    if isinstance(sibling, dict) and (new := frozenset(sibling) - frozenset(value[0])):
                        if new not in seen:
                            seen.add(new)
                            merged = [{**sibling, **value[0]}, *value[1:]]
                            yield f"{where}:+merged-{index}", _replace(doc, path, merged)


def _get(doc: Any, path: tuple[Any, ...]) -> Any:
    for step in path:
        doc = doc[step]
    return doc


def corpus() -> Iterator[tuple[str, str, Any]]:
    """(schema, source, document) for every document: examples, fixtures, extras, negatives.

    The extras are written here, not carried: documents that reach the parts of a schema the carried
    ones do not (branches, conditionals, optional properties), so that a model leaving out one of
    those constraints disagrees with the reference on some variant.
    """
    for file, schema in EXAMPLES.items():
        yield schema, f"examples/{file}", read_data(DATA / "examples" / file)
    for file, schema in FIXTURES.items():
        yield schema, file, read_data(REPO / file)
    for file, schema in NEW_EXAMPLES.items():
        yield schema, file, read_data(DATA / file)
    for directory in sorted((DATA / "extra").iterdir()):
        for case in sorted(directory.iterdir()):
            yield directory.name, f"extra/{directory.name}/{case.name}", read_data(case)
    for directory in sorted((DATA / "negative").iterdir()):
        for case in sorted(directory.iterdir()):
            yield directory.name, f"negative/{directory.name}/{case.name}", read_data(case)["data"]
