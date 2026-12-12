"""Reads YAML (1.2, as sdlc-harness's `yaml` parser reads it), JSON and markdown frontmatter.

Ported from sdlc-harness `packages/core/src/load.ts` (21adf8c), which reads YAML with `yaml` 2.9.1
(`YAML.parse`: YAML 1.2 core schema, keys made strings, at most 100 weighted aliases). Where that
parser would keep going with something no schema can mean, this one refuses instead: a duplicate
JSON key, keys that become the same string, a collection as a key, a tag outside the core schema or
one its text does not fit, an alias inside its own anchor, aliases of empty collections past the
limit (an empty collection weighs 1 here, 0 in `yaml`), an integer beyond JavaScript's safe range,
and a file that is not `.json`, `.yaml` or `.yml`. It also refuses what it would read differently
from `yaml`: a `%YAML` version other than 1.2, and U+0085, U+2028 or U+2029, which it breaks lines at.
"""

import json
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.events import (
    AliasEvent,
    CollectionEndEvent,
    CollectionStartEvent,
    DocumentStartEvent,
    MappingStartEvent,
    NodeEvent,
    ScalarEvent,
)

_FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", re.DOTALL)
_LEADING_BLANK_LINES = re.compile(r"\A\s*\n")

# The YAML 1.2 core schema's plain scalars, as `yaml` resolves them; everything else is a string.
_NULL = re.compile(r"(?:~|[Nn]ull|NULL)?\Z")
_BOOL = re.compile(r"(?:[Tt]rue|TRUE|[Ff]alse|FALSE)\Z")
_INT = re.compile(r"[-+]?[0-9]+\Z|0o[0-7]+\Z|0x[0-9a-fA-F]+\Z")
_FLOAT = re.compile(r"[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?\Z")
_INFINITY = re.compile(r"[-+]?\.(?:inf|Inf|INF)\Z")
_NAN = re.compile(r"\.(?:nan|NaN|NAN)\Z")
_CORE = "tag:yaml.org,2002:"
_MAX_ALIASES = 100
_MAX_SAFE_INTEGER = 2**53 - 1  # JavaScript's Number.MAX_SAFE_INTEGER
# Line breaks to this parser, as in YAML 1.1, and ordinary characters to `yaml`, as in YAML 1.2.
_OLD_LINE_BREAKS = re.compile("[\x85\u2028\u2029]")


class DataError(ValueError):
    """A data file that cannot be read as YAML, JSON or frontmatter."""


@dataclass
class _Node:
    kind: str  # "scalar", "seq", "map" or "alias"
    value: Any = None  # a scalar's value or an alias's anchor name
    items: list["_Node"] = field(default_factory=list)  # a map's keys and values, alternating
    anchor: str | None = None
    target: "_Anchor | None" = None  # the anchor an alias named where it stands, once read


@dataclass
class _Anchor:
    node: _Node
    count: int = 1
    weight: int = 0
    value: Any = None
    done: bool = False


def _resolve(text: str) -> str:
    """The core schema tag a plain scalar resolves to."""
    for name, pattern in (("null", _NULL), ("bool", _BOOL), ("int", _INT), ("float", _FLOAT)):
        if pattern.match(text):
            return _CORE + name
    return _CORE + ("float" if _INFINITY.match(text) or _NAN.match(text) else "str")


def _construct(tag: str, text: str) -> Any:
    if tag == _CORE + "str":
        return text
    if tag == _CORE + "null" and _NULL.match(text):
        return None
    if tag == _CORE + "bool" and _BOOL.match(text):
        return text.lower() == "true"
    if tag == _CORE + "int" and _INT.match(text):
        base = {"0o": 8, "0x": 16}.get(text[:2])
        return _safe_integer(int(text[2:], base) if base else _decimal_integer(text), text)
    if tag == _CORE + "float":
        if _NAN.match(text):
            return math.nan
        if _INFINITY.match(text):
            return -math.inf if text.startswith("-") else math.inf
        if _resolve(text) == _CORE + "float":  # `yaml`'s float has a point or an exponent
            return float(text)
    raise DataError(f"invalid YAML: unsupported tag {tag} for {text!r}")


def _decimal_integer(text: str) -> int:
    """A decimal integer, refused before conversion when it has more digits than a safe one can."""
    if len(text.lstrip("+-").lstrip("0")) > len(str(_MAX_SAFE_INTEGER)):
        raise DataError(f"integer {text[:20]}... is beyond JavaScript's safe integers")
    return int(text)


def _safe_integer(value: int, text: str) -> int:
    """sdlc-harness reads an integer as a JavaScript number, which rounds one beyond 2^53 - 1."""
    if abs(value) > _MAX_SAFE_INTEGER:
        raise DataError(f"integer {text[:20]} is beyond JavaScript's safe integers")
    return value


def _scalar(event: ScalarEvent) -> Any:
    """A scalar's value: quoted and `!`-tagged scalars are strings, plain ones resolve as the core schema says."""
    tag = None if event.tag is None else str(event.tag)
    if tag == "!" or (tag is None and not event.implicit[0]):
        return event.value
    return _construct(tag or _resolve(event.value), event.value)


def _tree(text: str) -> _Node | None:
    """The document's node tree, with aliases kept as aliases (built from events, without recursion)."""
    root: list[_Node] = []
    stack: list[list[_Node]] = [root]
    documents = 0
    for event in YAML(typ="safe", pure=True).parse(text):
        if isinstance(event, DocumentStartEvent):
            documents += 1
            if documents > 1:
                raise DataError("invalid YAML: more than one document")
            if event.version not in (None, (1, 2)):
                raise DataError(f"invalid YAML: version {event.version} (only 1.2 is read)")
        if isinstance(event, CollectionEndEvent):
            stack.pop()
        if not isinstance(event, NodeEvent):
            continue
        if isinstance(event, AliasEvent):
            node = _Node("alias", event.anchor)
        elif isinstance(event, ScalarEvent):
            node = _Node("scalar", _scalar(event), anchor=event.anchor)
        else:  # the only other node events start a sequence or a mapping
            start = cast(CollectionStartEvent, event)
            kind = "map" if isinstance(start, MappingStartEvent) else "seq"
            if start.tag not in (None, "!", _CORE + kind):
                raise DataError(f"invalid YAML: unsupported tag {start.tag} on a {kind}")
            node = _Node(kind, anchor=start.anchor)
        stack[-1].append(node)
        if node.kind in ("map", "seq"):
            stack.append(node.items)
    return root[0] if root else None


def _js_number(value: float) -> str:
    """A number as JavaScript's String() writes it, which is how `yaml` makes a number key a string."""
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "Infinity" if value > 0 else "-Infinity"
    if value.is_integer() and abs(value) <= _MAX_SAFE_INTEGER:
        return str(int(value))
    if 1e-6 <= abs(value) < 1e21:  # the shortest digits that round-trip, written out positionally
        digits = format(Decimal(repr(value)), "f")
        return digits.rstrip("0").rstrip(".") if "." in digits else digits
    mantissa, exponent = repr(value).split("e")
    return f"{mantissa}e{'-' if exponent.startswith('-') else '+'}{exponent.lstrip('+-').lstrip('0')}"


def _key(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return _js_number(float(value)) if isinstance(value, float) else str(value)
    if isinstance(value, str):
        return value
    raise DataError("invalid YAML: a mapping key must be a scalar")


def _identity(value: Any) -> tuple[str, Any]:
    """A key's identity for `yaml`'s duplicate test: equal values of one JavaScript type are the same
    key (1 and 1.0 are; 1 and true are not, which the type keeps apart where Python would not)."""
    kind = (
        "null"
        if value is None
        else "boolean" if isinstance(value, bool) else "number" if isinstance(value, int | float) else "string"
    )
    return kind, value


class _Builder:
    """Turns the tree into data as `yaml`'s toJS does, counting aliases as it does."""

    def __init__(self) -> None:
        self.anchors: dict[str, _Anchor] = {}

    def weight(self, node: _Node) -> int:
        """How much an alias of this node expands, as `yaml` counts it; an empty collection weighs 1
        here (0 in `yaml`, which leaves aliases of empty collections uncounted)."""
        if node.target is not None:
            return node.target.count * node.target.weight
        if node.kind in ("seq", "map"):
            return max((self.weight(item) for item in node.items), default=1)
        return 1

    def build(self, node: _Node) -> Any:
        if node.kind == "alias":
            anchor = self.anchors.get(node.value)
            if anchor is None:
                raise DataError(f"invalid YAML: alias *{node.value} has no anchor before it")
            if not anchor.done:
                raise DataError(f"invalid YAML: alias *{node.value} is inside its own anchor")
            node.target = anchor
            anchor.count += 1
            if anchor.weight == 0:
                anchor.weight = self.weight(anchor.node)
            if anchor.count * anchor.weight > _MAX_ALIASES:
                raise DataError("invalid YAML: excessive alias count")
            return anchor.value
        anchor = None
        if node.anchor is not None:
            anchor = self.anchors[node.anchor] = _Anchor(node)
        value = self.collection(node) if node.kind in ("seq", "map") else node.value
        if anchor is not None:
            anchor.value, anchor.done = value, True
        return value

    def collection(self, node: _Node) -> Any:
        if node.kind == "seq":
            return [self.build(item) for item in node.items]
        result: dict[str, Any] = {}
        seen: set[tuple[str, Any]] = set()
        for key_node, value_node in zip(node.items[::2], node.items[1::2], strict=True):
            key = self.build(key_node)
            name = _key(key)
            if _identity(key) in seen or name in result:
                raise DataError(f"duplicate key: {name!r}")
            seen.add(_identity(key))
            result[name] = self.build(value_node)
        return result


def parse_yaml(text: str) -> Any:
    """Parses YAML 1.2 as sdlc-harness does: `on`, `yes` and `1_000` stay strings, `010` is 10, `<<` is
    a key like any other, keys become strings, and a duplicate key is refused."""
    if _OLD_LINE_BREAKS.search(text):
        raise DataError("invalid YAML: U+0085, U+2028 and U+2029 are line breaks to this reader only")
    try:
        tree = _tree(text)
        return None if tree is None else _Builder().build(tree)
    except YAMLError as error:
        raise DataError(f"invalid YAML: {getattr(error, 'problem', None) or error}") from error
    except AssertionError as error:  # ruamel asserts on a directive it cannot read, such as %YAML 1.3
        raise DataError(f"invalid YAML: {error}") from error
    except RecursionError as error:
        raise DataError("invalid YAML: nested too deeply") from error


def _refuse_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DataError(f"duplicate key {key!r}")
        result[key] = value
    return result


def _refuse_constant(name: str) -> Any:
    raise DataError(f"{name} is not JSON")


def parse_json(text: str) -> Any:
    """Parses JSON, refusing a duplicate key and the non-standard NaN and Infinity."""
    try:
        return json.loads(
            text,
            object_pairs_hook=_refuse_duplicates,
            parse_constant=_refuse_constant,
            parse_int=lambda digits: _safe_integer(_decimal_integer(digits), digits),
        )
    except json.JSONDecodeError as error:
        raise DataError(f"invalid JSON: {error}") from error
    except RecursionError as error:
        raise DataError("invalid JSON: nested too deeply") from error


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
