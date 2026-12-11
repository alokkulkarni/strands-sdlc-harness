"""Reads YAML (1.2, as sdlc-harness's `yaml` parser reads it), JSON and markdown frontmatter.

Ported from sdlc-harness `packages/core/src/load.ts` (21adf8c). Two deliberate differences:
JSON with a duplicate key is refused (as YAML already is), and an unknown extension is an error.
"""

import json
import re
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.constructor import SafeConstructor
from ruamel.yaml.error import YAMLError
from ruamel.yaml.nodes import ScalarNode

_FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.DOTALL)
_LEADING_BLANK_LINES = re.compile(r"\A\s*\n")


class DataError(ValueError):
    """A data file that cannot be read as YAML, JSON or frontmatter."""


class _Constructor(SafeConstructor):
    """Keeps timestamps as the strings they are written as; the JSON Schema formats check them."""

    def construct_yaml_timestamp(self, node: ScalarNode, values: Any = None) -> str:
        return str(self.construct_scalar(node))


_Constructor.add_constructor("tag:yaml.org,2002:timestamp", _Constructor.construct_yaml_timestamp)


def parse_yaml(text: str) -> Any:
    """Parses YAML 1.2: `on`, `yes` and `off` stay strings, `010` is 10, duplicate keys are refused."""
    yaml = YAML(typ="safe", pure=True)
    yaml.Constructor = _Constructor
    try:
        return yaml.load(text)
    except YAMLError as error:
        problem = getattr(error, "problem", None) or str(error)
        if "duplicate" in str(error):
            raise DataError(f"duplicate key: {problem}") from error
        raise DataError(f"invalid YAML: {problem}") from error


def _refuse_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DataError(f"duplicate key {key!r}")
        result[key] = value
    return result


def parse_json(text: str) -> Any:
    """Parses JSON, refusing a duplicate key."""
    try:
        return json.loads(text, object_pairs_hook=_refuse_duplicates)
    except json.JSONDecodeError as error:
        raise DataError(f"invalid JSON: {error}") from error


def read_data(path: Path) -> Any:
    """Reads a `.json`, `.yaml` or `.yml` file."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return parse_json(text)
    if path.suffix in (".yaml", ".yml"):
        return parse_yaml(text)
    raise DataError(f"{path}: not a .json, .yaml or .yml file")


def parse_frontmatter(text: str) -> tuple[Any, str]:
    """Splits markdown into its YAML frontmatter and the body, without the blank lines that open it."""
    match = _FRONTMATTER.match(text)
    if match is None:
        raise DataError("no YAML frontmatter (expected a leading --- block)")
    return parse_yaml(match.group(1)), _LEADING_BLANK_LINES.sub("", match.group(2), count=1)
