"""Eval cases and their scoring: the carried REQ-QA-003 on Strands (D-73).

A case is `<suite>/<agent or skills>/<case>/prompt.md` (frontmatter, then the prompt) with its graders in
`graders/*.md`, or a stack case's `case.yaml` beside a scaffold script (carried from sdlc-harness `evals/`,
21adf8c). The carried runner was `claude plugin eval`; its thresholds carry over: a run scores its graders' weighted
mean and passes at the threshold (0.8), a case passes when at least two-thirds of its runs pass and its mean score
reaches the threshold, and a median turns, cost or duration more than 25% above the case's own budget or the last
kept result fails it as `regressed`. Nothing here calls a model: the runner fills in each run's results.
"""

import json
import re
import statistics
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from sdlc_core.load import parse_frontmatter, parse_yaml

THRESHOLD = 0.8
REGRESSION = 1.25  # a median more than 25% above its budget or the last kept result regresses
_EPSILON = 1e-9


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _compiles(name: str, pattern: str) -> None:
    try:
        re.compile(pattern)
    except re.error as e:
        raise ValueError(f"grader {name}: {pattern!r} is not a regular expression: {e}") from e


class Target(_Frozen):
    """What a regex grader searches: the final message, or a file of the run's final worktree (a relative path)."""

    source: Literal["message", "file"] = "message"
    path: str | None = None

    @model_validator(mode="after")
    def _inside(self) -> "Target":
        if self.source == "file":
            parts = PurePosixPath(self.path or "").parts
            if not parts or parts[0] == "/" or ".." in parts or "\\" in (self.path or ""):
                raise ValueError(f"a file target is a relative path inside the worktree, not {self.path!r}")
        return self


class Grader(_Frozen):
    """One grader. `tool_used` counts the calls of `tool` whose JSON input `input_match` searches, passing at `min`
    (default 1) up to `max`; `regex` searches the final message, or the file its `target` names; `llm` is judged by
    the runner's judge against `criteria` (the file's body); `verify` runs the case's `script` (its text is
    `program`) in the run's workspace after the turn and passes on exit 0 (owner 2026-12-28)."""

    name: str
    type: Literal["tool_used", "llm", "regex", "verify"]
    weight: float = Field(default=1.0, gt=0)
    tool: str | None = None
    input_match: str | None = None
    min: int | None = Field(default=None, ge=0)
    max: int | None = Field(default=None, ge=0)
    pattern: str | None = None
    target: Target | None = None
    criteria: str | None = None
    script: str | None = None
    program: str | None = None
    arm: str | None = None  # carried `claude plugin eval` ablation arm: no counterpart, there is one arm

    @model_validator(mode="after")
    def _complete(self) -> "Grader":
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"grader {self.name}: min {self.min} is above max {self.max}")
        if self.type == "tool_used":
            if not self.tool or not self.input_match:
                raise ValueError(f"grader {self.name}: tool_used needs tool and input_match")
            _compiles(self.name, self.input_match)
        elif self.type == "verify":
            if not self.script or self.program is None:
                raise ValueError(f"grader {self.name}: verify needs its script")
        elif self.type == "regex":
            if not self.pattern:
                raise ValueError(f"grader {self.name}: regex needs a pattern")
            _compiles(self.name, self.pattern)
        elif not (self.criteria or "").strip():
            raise ValueError(f"grader {self.name}: an llm grader needs its criteria")
        return self


class Budget(_Frozen):
    """A case's own budget; a median more than 25% above any part of it regresses."""

    turns: int | None = Field(default=None, gt=0)
    cost_usd: float | None = Field(default=None, gt=0)
    duration_seconds: float | None = Field(default=None, gt=0)


class Node(_Frozen):
    """The node a stack case runs as, on the runner's scratch change: its ID and its agent (`plugin/id`)."""

    id: str = Field(min_length=1)
    agent: str = Field(pattern=r"^[a-z0-9-]+/[a-z0-9-]+$")


class Stack(_Frozen):
    """A stack case's fixture (`<evals>/fixtures/<name>`), its red folder (committed over the fixture as the QA
    agent's commit, its message in `.message`), its node and what its host must give (`requires`, one need a line).
    The runner seeds them as the run's origin (owner 2026-12-28: scaffold.sh's counterpart)."""

    fixture: Path
    red: Path | None = None
    node: Node
    requires: tuple[str, ...] = ()


class Case(_Frozen):
    name: str = Field(min_length=1)
    suite: str
    dir: str  # relative to the evals root, `/`-separated
    prompt: str = Field(min_length=1)
    tags: tuple[str, ...] = ()
    max_turns: int = Field(gt=0)
    runs: int = Field(default=1, gt=0)
    timeout_seconds: int = Field(gt=0)
    allowed_tools: tuple[str, ...] = ()  # carried Claude Code tool names: the agents' own grants apply here
    budget: Budget | None = None
    stack: Stack | None = None
    graders: tuple[Grader, ...] = Field(min_length=1)


def _script(folder: Path, grader: Mapping[str, Any]) -> dict[str, Any]:
    """A verify grader with its script's text, read from the case folder: a regular file there, never a link."""
    if grader.get("type") != "verify":
        return dict(grader)
    name = str(grader.get("script") or "")
    path = folder / name
    if not name or "/" in name or path.is_symlink() or not path.is_file():
        raise ValueError(f"grader {grader.get('name')}: {name or 'its script'} is not a file of the case folder")
    return {**grader, "program": path.read_text(encoding="utf-8")}


def _graders(folder: Path, inline: Iterable[Mapping[str, Any]] = ()) -> tuple[Grader, ...]:
    out = [Grader(**_script(folder, g)) for g in inline]
    for file in sorted((folder / "graders").glob("*.md")) if (folder / "graders").is_dir() else ():
        meta, body = parse_frontmatter(file.read_text(encoding="utf-8"))
        meta = dict(meta or {})
        if meta.get("type") == "llm":
            meta["criteria"] = body.strip()
        out.append(Grader(name=file.stem, **meta))
    return tuple(out)


_FIXTURE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _fixture_name(name: object) -> str:
    """A stack case's fixture is one folder of `<evals>/fixtures`, named plainly: the runner copies it into the run's
    origin, where an agent reads it (security review 2026-12-28)."""
    if not isinstance(name, str) or not _FIXTURE_NAME.fullmatch(name):
        raise ValueError(f"a stack case's fixture is one plain folder name under fixtures/, not {name!r}")
    return name


def _unlinked(root: Path, *parts: str) -> Path:
    """`<root>/<parts>` with no link on the way from the evals root (security review 2026-12-28): a linked fixtures
    or red folder would take a stack case's files from elsewhere."""
    path = root.joinpath(*parts)
    if path.resolve() != root.resolve().joinpath(*parts):
        raise ValueError(f"the stack case's {'/'.join(parts)} is reached through a link")
    return path


def load_case(root: Path, folder: Path) -> Case:
    """Loads the case in `folder` (under the evals `root`); a case that cannot be graded is refused."""
    rel = folder.relative_to(root).as_posix()
    base: dict[str, Any] = {"suite": rel.split("/", 1)[0], "dir": rel}
    if (folder / "case.yaml").is_file():
        doc = parse_yaml((folder / "case.yaml").read_text(encoding="utf-8")) or {}
        execution, context = doc.get("execution") or {}, doc.get("context") or {}
        requires = folder / "requires"
        needs = requires.read_text(encoding="utf-8").split() if requires.is_file() else []
        return Case(
            name=doc.get("name", ""),
            prompt=str(execution.get("prompt") or "").strip(),
            tags=tuple(doc.get("tags") or ()),
            max_turns=execution.get("max_turns", 0),
            timeout_seconds=execution.get("timeout_seconds", 0),
            allowed_tools=tuple(execution.get("allowed_tools") or ()),
            stack=Stack(
                fixture=_unlinked(root, "fixtures", _fixture_name(context.get("fixture"))),
                red=_unlinked(root, rel, "red") if (folder / "red").is_dir() else None,
                node=Node.model_validate(context.get("node") or {}),
                requires=tuple(needs),
            ),
            graders=_graders(folder, doc.get("graders") or ()),
            **base,
        )
    meta, body = parse_frontmatter((folder / "prompt.md").read_text(encoding="utf-8"))
    meta = dict(meta or {})
    for key in ("tags", "allowed_tools"):
        meta[key] = tuple(meta.get(key) or ())
    return Case(prompt=body.strip(), graders=_graders(folder), **meta, **base)


def load_suite(root: Path, suite: str | None = None) -> list[Case]:
    """Every case under `root` (or one suite), ordered by folder; fixture folders are not cases. Names are unique."""
    top = root / suite if suite else root
    if suite and not top.is_dir():
        raise ValueError(f"no eval suite {suite} under {root}")
    folders = sorted(
        {p.parent for p in top.rglob("prompt.md")} | {p.parent for p in top.rglob("case.yaml")},
        key=lambda p: p.relative_to(root).as_posix(),
    )
    cases = [load_case(root, f) for f in folders if "fixtures" not in f.relative_to(root).parts]
    seen: set[str] = set()
    for case in cases:
        if case.name in seen:
            raise ValueError(f"two eval cases are named {case.name}")
        seen.add(case.name)
    return cases


# --- graders -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolCall:
    name: str
    input: Mapping[str, Any]


@dataclass(frozen=True)
class GraderResult:
    name: str
    passed: bool
    weight: float = 1.0
    detail: str = ""


def grade_tool_used(grader: Grader, calls: Iterable[ToolCall]) -> GraderResult:
    """Counts the calls of the grader's tool whose input, as JSON, the grader's `input_match` searches; passes at
    `min` (default 1) up to `max`."""
    pattern = re.compile(grader.input_match or "")
    count = sum(1 for c in calls if c.name == grader.tool and pattern.search(json.dumps(dict(c.input), sort_keys=True)))
    least = 1 if grader.min is None else grader.min
    if count < least:
        detail = (
            f"no {grader.tool} call matched" if count == 0 else f"{count} {grader.tool} calls matched, {least} needed"
        )
        return GraderResult(grader.name, False, grader.weight, detail)
    if grader.max is not None and count > grader.max:
        calls_word = "call" if count == 1 else "calls"
        return GraderResult(
            grader.name, False, grader.weight, f"{count} {grader.tool} {calls_word} matched, at most {grader.max}"
        )
    return GraderResult(grader.name, True, grader.weight)


def grade_regex(grader: Grader, final_message: str, read: Callable[[str], str | None] | None = None) -> GraderResult:
    """Searches the final message, or the file of the final worktree its target names (`read` gives its text, None
    when it cannot be read)."""
    target = grader.target
    if target is not None and target.source == "file":
        path = target.path or ""
        text = read(path) if read is not None else None
        if text is None:
            return GraderResult(grader.name, False, grader.weight, f"{path} cannot be read")
        hit = re.search(grader.pattern or "", text) is not None
        return GraderResult(grader.name, hit, grader.weight, "" if hit else f"{path} does not match")
    hit = re.search(grader.pattern or "", final_message) is not None
    return GraderResult(grader.name, hit, grader.weight, "" if hit else "the final message does not match")


def grade_verify(grader: Grader, exit_code: int, output: str) -> GraderResult:
    """The case's verify script, run in the run's workspace: passes on exit 0; a failure names its last line."""
    if exit_code == 0:
        return GraderResult(grader.name, True, grader.weight)
    last = next((line for line in reversed(output.splitlines()) if line.strip()), "")
    return GraderResult(grader.name, False, grader.weight, f"{grader.script} exited {exit_code}: {last}".rstrip(": "))


# --- scoring -------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunResult:
    graders: tuple[GraderResult, ...]
    turns: int
    cost_usd: float  # the agent's; the judge's is counted toward the cap, not the case's cost
    duration_seconds: float
    judge_cost_usd: float = 0.0
    error: str | None = None

    @property
    def score(self) -> float:
        total = sum(g.weight for g in self.graders)
        if self.error is not None or total == 0:
            return 0.0
        return sum(g.weight for g in self.graders if g.passed) / total

    def passed(self, threshold: float = THRESHOLD) -> bool:
        return self.score + _EPSILON >= threshold


@dataclass(frozen=True)
class Kept:
    """The medians of the last kept result for the same case, model and Strands version."""

    turns: float
    cost_usd: float
    duration_seconds: float


@dataclass(frozen=True)
class CaseResult:
    name: str
    runs: tuple[RunResult, ...]
    status: Literal["passed", "failed", "regressed"]
    passes: int
    pass_rate: float
    mean_score: float
    median_turns: float
    median_cost_usd: float
    median_duration_seconds: float
    reasons: tuple[str, ...] = field(default=())


def runs_for(case: Case, override: int | None = None) -> int:
    """At least three runs a case (REQ-QA-003); a newly added case's one validating run (carried decision 114) is
    asked for, since which cases a change adds is the CI selection's to know (M10)."""
    return override if override is not None else max(3, case.runs)


def _over(median: float, limit: float | None) -> bool:
    return limit is not None and median > limit * REGRESSION + _EPSILON


def judge_case(
    case: Case, runs: Sequence[RunResult], *, threshold: float = THRESHOLD, kept: Kept | None = None
) -> CaseResult:
    passes = sum(r.passed(threshold) for r in runs)
    mean = statistics.fmean(r.score for r in runs) if runs else 0.0
    medians = {
        "turns": float(statistics.median(r.turns for r in runs)) if runs else 0.0,
        "cost": float(statistics.median(r.cost_usd for r in runs)) if runs else 0.0,
        "duration": float(statistics.median(r.duration_seconds for r in runs)) if runs else 0.0,
    }
    reasons: list[str] = []
    if not runs or passes * 3 < len(runs) * 2:
        reasons.append(f"{passes} of {len(runs)} runs passed; two-thirds must")
    if mean + _EPSILON < threshold:
        reasons.append(f"mean score {mean:.2f} is below {threshold}")
    status: Literal["passed", "failed", "regressed"] = "failed" if reasons else "passed"
    if status == "passed":
        budget = case.budget or Budget()
        limits = [
            ("turns", medians["turns"], budget.turns, kept.turns if kept else None),
            ("cost", medians["cost"], budget.cost_usd, kept.cost_usd if kept else None),
            ("duration", medians["duration"], budget.duration_seconds, kept.duration_seconds if kept else None),
        ]
        for what, median, own, last in limits:
            if _over(median, own):
                reasons.append(f"median {what} {median:g} is more than 25% above its budget {own:g}")
            if _over(median, last):
                reasons.append(f"median {what} {median:g} is more than 25% above the last kept result {last:g}")
        if reasons:
            status = "regressed"
    return CaseResult(
        name=case.name,
        runs=tuple(runs),
        status=status,
        passes=passes,
        pass_rate=passes / len(runs) if runs else 0.0,
        mean_score=mean,
        median_turns=medians["turns"],
        median_cost_usd=medians["cost"],
        median_duration_seconds=medians["duration"],
        reasons=tuple(reasons),
    )


def exit_code(results: Iterable[CaseResult], *, partial: bool) -> int:
    """2 when the cap stopped the run (never a green run with cases not evaluated), 1 when a case failed or
    regressed, else 0 (carried from `tools/evals/run.sh` and `changed.mjs`)."""
    if partial:
        return 2
    return 1 if any(r.status != "passed" for r in results) else 0
