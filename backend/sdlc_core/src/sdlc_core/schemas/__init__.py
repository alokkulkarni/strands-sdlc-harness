"""Pydantic models of the schemas carried from sdlc-harness (REQ-STA-004), and `validate_schema`.

Each schema is one module here, named after it (`harness-config` → `harness_config.py`), defining
`NAME` and `Model`. `validate_schema` is the port of sdlc-harness `validateSchema`: it returns findings
with `rule="schema"` instead of raising.
"""

import importlib
import pkgutil
from functools import cache
from typing import Any

from pydantic import BaseModel, ValidationError
from pydantic_core import ErrorDetails

from sdlc_core.issues import Issue, Result


@cache
def _models() -> dict[str, type[BaseModel]]:
    models: dict[str, type[BaseModel]] = {}
    for module in pkgutil.iter_modules(__path__):
        if not module.name.startswith("_"):
            loaded = importlib.import_module(f"{__name__}.{module.name}")
            models[loaded.NAME] = loaded.Model
    return models


SCHEMA_NAMES: tuple[str, ...] = tuple(sorted(_models()))


def model_for(name: str) -> type[BaseModel]:
    """The model of a schema, by its carried name."""
    try:
        return _models()[name]
    except KeyError:
        raise KeyError(f"unknown schema: {name}") from None


_KEY_ERRORS = frozenset({"missing", "extra_forbidden"})


def _pointer(detail: ErrorDetails, data: Any) -> str:
    """The JSON pointer (RFC 6901) in `data` of a Pydantic error, `/` for the document itself.

    `loc` mixes document keys and indices with union branch names (`("either", "B", "n")`) and the
    `"[key]"` of a key error, and a key may contain `/` or `~`. The pointer names only steps found in
    the document, and the last step of a missing or unknown key.
    """
    loc, steps, current = detail["loc"], [], data
    for index, step in enumerate(loc):
        if isinstance(current, dict) and isinstance(step, str) and step in current:
            current = current[step]
        elif isinstance(current, list) and isinstance(step, int) and 0 <= step < len(current):
            current = current[step]
        elif not (index == len(loc) - 1 and detail["type"] in _KEY_ERRORS):
            continue
        steps.append(str(step).replace("~", "~0").replace("/", "~1"))
    return "/" + "/".join(steps)


# Model-level conditionals that Ajv reports at the property its `then` branch constrains.
_THEN_AT = {"read_only_writes": "tools", "invokes_without_task": "tools"}


def issues_from(error: ValidationError, data: Any) -> list[Issue]:
    issues = []
    for detail in error.errors():
        path = _pointer(detail, data)
        if detail["type"] in _THEN_AT:
            path = path.rstrip("/") + "/" + _THEN_AT[detail["type"]]
        issues.append(Issue("schema", path, detail["msg"]))
    return issues


def validate_schema(name: str, data: Any) -> Result:
    """Validates data against one of the carried schemas."""
    model = model_for(name)
    try:
        model.model_validate(data)
    except ValidationError as error:
        return Result(issues_from(error, data))
    return Result()
