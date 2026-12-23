"""What every schema model shares: strict validation, JSON Schema's optional fields, formats and uniqueness.

The models mirror the carried JSON Schemas (Ajv 2020, strict). The conventions that make Pydantic agree:
- `extra="forbid"` for `additionalProperties: false`, and `strict=True` so nothing is coerced
  (a JSON Schema integer is never a bool or a string).
- An optional property may be absent but not `null`: `Opt[T]` refuses an explicit `null`, and a field
  that is absent keeps its default without validation, so `model_dump(exclude_unset=True)` round-trips.
- `format` is checked by `sdlc_core.formats`, with ajv-formats semantics; values stay strings.
- `pattern` follows ECMAScript: write `[0-9]` for `\\d`, `JS_NON_SPACE` for `\\S` and `JS_DOT` for `.`;
  Rust's `$` already means end of text.
- `type: integer` is `Int`, which takes an integral float as JavaScript does.
"""

from collections.abc import Sequence
from typing import Annotated, Any, Literal, TypeVar

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field
from pydantic.alias_generators import to_camel
from pydantic_core import PydanticCustomError

from sdlc_core.formats import JS_SPACE, is_date, is_date_time, is_uri

T = TypeVar("T")


class Strict(BaseModel):
    """Base of every schema model: camelCase keys, unknown keys refused, no coercion."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        alias_generator=to_camel,
        validate_by_alias=True,
        validate_by_name=False,
        serialize_by_alias=True,
        allow_inf_nan=False,
    )


class Open(Strict):
    """Base of an object schema that allows properties it does not name (`additionalProperties` unset)."""

    model_config = ConfigDict(extra="allow")


def _not_null[V](value: V) -> V:
    if value is None:
        raise PydanticCustomError("not_null", "must not be null")
    return value


# An optional property: absent is fine, an explicit null is not.
Opt = Annotated[T | None, BeforeValidator(_not_null)]


def _format(name: str, check: Any) -> AfterValidator:
    def validate(value: str) -> str:
        if not check(value):
            raise PydanticCustomError("format", 'must match format "{format}"', {"format": name})
        return value

    return AfterValidator(validate)


Date = Annotated[str, _format("date", is_date)]
DateTime = Annotated[str, _format("date-time", is_date_time)]
Uri = Annotated[str, _format("uri", is_uri)]


def _unique[V](items: Sequence[V]) -> Sequence[V]:
    if len(set(items)) != len(items):
        raise PydanticCustomError("unique_items", "must not have duplicate items")
    return items


# `uniqueItems: true` on a list of strings: Unique[list[str]]. (Python's equality is not JSON's for
# numbers and booleans, so a list of those would need JSON equality.)
Unique = Annotated[T, AfterValidator(_unique)]


def _integral(value: Any) -> Any:
    return int(value) if isinstance(value, float) and value.is_integer() else value


# `type: integer`. JavaScript has one number type, so Ajv takes 1.0 as an integer; a bool is not one.
Int = Annotated[int, BeforeValidator(_integral)]


def _not_bool(value: Any) -> Any:
    if isinstance(value, bool):
        raise PydanticCustomError("const", "must be a number, not a boolean")
    return value


# `const: 1` and numeric enums. A `Literal` takes `True` for 1 (they hash alike); the schemas refuse it.
NotBool = BeforeValidator(_not_bool)
One = Annotated[Literal[1], NotBool]

# ECMAScript's `\S`, and `.`, which matches no line terminator (JS_SPACE is ECMAScript's `\s`).
JS_NON_SPACE = f"[^{JS_SPACE}]"
JS_DOT = "[^\n\r\u2028\u2029]"

# The profile enum of the carried schemas, with `smart` added (ADR-0011, D-45).
Profile = Literal["lite", "regulated", "smart"]

# D-56 (ADR-0013): which limit paused a run or a plan node.
PausedReason = Literal["turn-limit", "tool-call-limit"]


def check_paused_reason(status: str, reason: str | None) -> None:
    """D-56: a run or node paused at a limit names the limit; nothing else carries a paused reason."""
    if status == "paused-limit" and reason is None:
        raise PydanticCustomError("required", "pausedReason is required when status is paused-limit")
    if status != "paused-limit" and reason is not None:
        raise PydanticCustomError("not", "pausedReason is only for status paused-limit")


# agent-definition `$defs/gateId`: the single gate ID list, which other schemas reference.
GateId = Literal[
    "clarified",
    "spec-integrity",
    "spec-freeze-approval",
    "tests-red-first",
    "critic-verdict",
    "validator",
    "security",
    "citations",
    "sme-rule-confirmation",
    "sme-plan-approval",
    "pr-approval",
    "equivalence",
    "prod-release-approval",
    "evidence-complete",
    "model-register",
    "docs-valid",
    "cross-squad-approval",
    "feature-acceptance",
    "characterisation-green",
    "parallel-run-approval",
    "intent-accepted",
    "conformance-accepted",
    "delivery-valid",
]

CHANGE_ID = r"^CHG-[0-9]{4,}$"
SHA256 = r"^[a-f0-9]{64}$"
SLUG = r"^[a-z][a-z0-9-]+$"


class AgentSession(Strict):
    """gate-verdict `$defs/agentSession`, also used by artifact-frontmatter (D-27)."""

    squad_session_id: Annotated[str, Field(pattern=r"^SQS-[a-z][a-z0-9-]*-[0-9A-HJKMNP-TV-Z]{26}$")]
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    agent: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{2,40}$")]
    agent_run_id: Annotated[str, Field(min_length=1)]


def present(model: BaseModel, name: str) -> bool:
    """Whether the document had the property (absent and defaulted are the same to a JSON Schema)."""
    return name in model.model_fields_set


def require(model: BaseModel, *names: str, because: str) -> None:
    """A conditional's `then: {required: [...]}`: refuses the document if a property is absent."""
    for name in names:
        if not present(model, name):
            alias = type(model).model_fields[name].alias or name
            raise PydanticCustomError(
                "required", "must have required property '{name}' {because}", {"name": alias, "because": because}
            )
