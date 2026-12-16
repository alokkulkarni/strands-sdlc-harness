"""The verdict a reviewer writes, read from the gate-verdict schema itself (carried DEV-210; REQ-GOV-006; carried SDD 02
§5), so the refusal, the reviewers' skills and the schema never disagree.

Ported from sdlc-harness `21adf8c` `packages/cli/src/verdict-shape.ts`. Upstream reads the schema's JSON file; here the
schema is `sdlc_core`'s model, read through its JSON Schema, and its findings are Pydantic's: a missing key, a key the
schema does not allow and a value outside an enumeration are named by their field, as upstream names Ajv's.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from functools import cache
from typing import Any

from pydantic import ValidationError
from sdlc_core.schemas import issues_from, model_for

# The top-level fields a reviewer writes; the harness fills every other one (change, node, gate, time, hashes).
WRITTEN = ("verdict", "reviewer", "authors", "reviewedCommit", "summary", "findings")
# The fields the harness fills; given in the verdict they are replaced.
FILLED = ("schemaVersion", "changeId", "node", "gate", "createdAt", "specFreezeHash", "diffHash")
_REQUIRED = re.compile(r"must have required property '([^']+)'")


@cache
def _schema() -> dict[str, Any]:
    return model_for("gate-verdict").model_json_schema(by_alias=True)


def _or(xs: Sequence[object]) -> str:
    return f"{', '.join(map(str, xs[:-1]))} or {xs[-1]}" if len(xs) > 1 else str(xs[0])


def _and(xs: Sequence[str]) -> str:
    return f"{', '.join(xs[:-1])} and {xs[-1]}" if len(xs) > 1 else (xs[0] if xs else "")


def _at(path: str) -> Mapping[str, Any]:
    """The schema at a verdict's JSON pointer (array indices step into items; `$ref`s and optional fields followed)."""
    root = _schema()

    def deref(s: Mapping[str, Any]) -> Mapping[str, Any]:
        s = next((x for x in s.get("anyOf", []) if x.get("type") != "null"), s)
        ref = s.get("$ref", "")
        return root["$defs"].get(ref.removeprefix("#/$defs/"), {}) if ref.startswith("#/$defs/") else s

    s: Mapping[str, Any] = root
    for part in filter(None, path.split("/")):
        s = deref(s)
        s = (s.get("items") if part.isdigit() else s.get("properties", {}).get(part)) or {}
    return deref(s)


def verdict_shape() -> str:
    """The verdict's shape in a few lines, for the reviewers' skills and the refusal."""
    p = _schema()["properties"]
    finding = _at("/findings/0")
    required = finding.get("required", [])
    reviewer = [k for k in _at("/reviewer").get("properties", {}) if k not in ("kind", "id")]
    return "\n".join(
        [
            f"- Top level: only {_and(WRITTEN)}; the CLI fills the change, node, gate, time and hashes, and "
            "`reviewedCommit` with HEAD (leave it out: only a tests-red-first attestation names its red commit, and a "
            "person's approval the commit reviewed).",
            f"- `verdict`: {_or(p['verdict']['enum'])}.",
            f"- `reviewer`: `kind` ({_or(['agent', 'tool'])}; a person's approval is recorded with --human) and `id` "
            f"(your agent id); no other key but {_and(reviewer)}.",
            f"- `findings`: a list; each has {_and(required)}, and may have "
            f"{_and([k for k in finding.get('properties', {}) if k not in required])}; `severity` is "
            f"{_or(_at('/findings/0/severity')['enum'])}.",
            f"- `summary`: at most {_at('/summary').get('maxLength', 0)} characters.",
        ]
    )


def _label(path: str) -> str:
    out = ""
    for part in filter(None, path.split("/")):
        out = f"{out}[{part}]" if part.isdigit() else f"{out}.{part}" if out else part
    return out


def _value_at(v: Any, path: str) -> Any:
    for part in filter(None, path.split("/")):
        v = (
            v[int(part)]
            if isinstance(v, list) and part.isdigit() and int(part) < len(v)
            else (v.get(part) if isinstance(v, dict) else None)
        )
    return v


def input_problems(given: Mapping[str, Any], probe: Any) -> list[str]:
    """Every problem of the verdict a reviewer wrote, at once and with the allowed values (carried DEV-210): keys the
    harness does not know (never dropped), then the schema's findings on the verdict as the harness would complete it
    (`probe`), each named by its field. A key the harness fills is replaced, not refused."""
    problems = [
        f"{k} is not a verdict field (allowed: {', '.join(WRITTEN)}): put what it says in summary or findings, citing "
        "a file by its path (reports are attached by the agent that ran them, or the orchestrator)"
        for k in given
        if k not in WRITTEN and k not in FILLED
    ]
    try:
        model_for("gate-verdict").model_validate(probe)
        return problems
    except ValidationError as error:
        found = zip(error.errors(), issues_from(error, probe), strict=True)
    for detail, issue in found:
        path = "" if issue.path == "/" else issue.path
        where = _label(path)
        kind = detail["type"]
        required = _REQUIRED.search(issue.message)
        line: str | None
        if kind == "missing" or required:
            name = ".".join(x for x in (where, required.group(1) if required else "") if x)
            line = f"{name} is missing"
        elif kind == "extra_forbidden":
            parent = path.rsplit("/", 1)[0]
            # a top-level key is named above
            line = (
                f"{where} is not allowed (allowed: {', '.join(_at(parent).get('properties', {}))})" if parent else None
            )
        elif kind == "literal_error" and _at(path).get("enum"):
            line = f"{where} {json.dumps(_value_at(probe, path))} is not one of {', '.join(_at(path)['enum'])}"
        else:
            line = f"{where or 'the verdict'} {issue.message}"
        if line and line not in problems:
            problems.append(line)
    return problems


def summary_limit() -> int:
    """The verdict summary's maxLength, read from the gate-verdict schema itself (one source)."""
    return int(_at("/summary")["maxLength"])
