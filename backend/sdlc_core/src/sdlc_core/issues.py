"""Validation findings, ported from sdlc-harness `packages/core/src/issues.ts` (21adf8c)."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Issue:
    """One finding. `rule` names the check (e.g. "schema", "cycle"); `path` is a JSON pointer."""

    rule: str
    path: str
    message: str


@dataclass(frozen=True)
class Result:
    """The findings of one check; it passes when there are none."""

    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.issues
