"""evidence-pack: `.harness/changes/<change-id>/evidence/evidence.json`."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import (
    CHANGE_ID,
    SHA256,
    SLUG,
    DateTime,
    GateId,
    Int,
    One,
    Open,
    Opt,
    Profile,
    Strict,
    require,
)

NAME = "evidence-pack"

Count = Annotated[Int, Field(ge=0)]
Executor = Literal[
    "claude-code", "claude-code-headless", "copilot-ide", "copilot-cli", "copilot-cloud", "macos-host", "strands"
]


class Pr(Open):
    repo: str
    number: Opt[Int] = None
    branch: str
    base_branch: str
    linked: Opt[list[str]] = None


class SpecFreeze(Open):
    files: dict[str, Annotated[str, Field(pattern=SHA256)]]
    approved_by: str
    approved_at: DateTime


class PlanNode(Open):
    id: str
    agent: str
    executor: Executor
    attempts: Count
    # ADR-0013 (D-63): a pinned node paused at its turn or tool-call limit.
    status: Literal[
        "pending",
        "ready",
        "running",
        "awaiting-gates",
        "complete",
        "failed",
        "blocked",
        "paused-budget",
        "paused-limit",
        # ADR-0014 (D-97): waiting for a person's answer.
        "paused-ask",
    ]


class Plan(Open):
    nodes: list[PlanNode]


class TddResult(Strict):
    """`$defs/tddResult`."""

    commit: Annotated[str, Field(pattern=r"^[0-9a-f]{7,40}$")]
    failed: Count
    passed: Count
    report: Opt[str] = None


class TddCommit(Strict):
    ac: str
    red: TddResult
    green: TddResult


class Attachment(Strict):
    kind: Literal[
        "recipe-log",
        "equivalence-diff",
        "parallel-run-plan",
        "scan-report",
        "sbom",
        "test-report",
        "deploy-record",
        "solution-architecture",
        "delivery-report",
        "other",
    ]
    path: str
    description: Opt[str] = None


class Suite(Open):
    name: str
    kind: Literal["unit", "integration", "contract", "e2e", "ui", "characterisation", "equivalence", "performance"]
    passed: Int
    failed: Int
    skipped: Opt[Int] = None
    report: Opt[str] = None


class Tests(Open):
    suites: list[Suite]
    coverage: Opt[dict[str, float]] = None


class Scan(Open):
    tool: str
    kind: Literal["sast", "sca", "secrets", "iac", "container", "dast"]
    blocking: Count
    critical: Count
    high: Count
    medium: Count
    low: Count
    report: Opt[str] = None


class Security(Open):
    scans: list[Scan]
    sbom: str


class ModelUse(Open):
    node: str
    alias: str
    binding: Literal["claude-code", "copilot-ide", "copilot-cli", "copilot-cloud", "model-tasks"]
    provider: Literal["anthropic", "bedrock", "copilot", "vertex", "foundry"]
    model: str
    input_tokens: Int
    output_tokens: Int
    cost_usd: float


class Versions(Open):
    harness: str
    plugins: dict[str, str]
    runner_image: Opt[str] = None
    tools: Opt[dict[str, str]] = None


class Approval(Open):
    gate: GateId
    by: str
    at: DateTime
    reference: Opt[str] = None


class Feature(Strict):
    jira_key: Opt[Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]+-[0-9]+$")]] = None
    squad: Annotated[str, Field(pattern=SLUG)]
    platform: Opt[Annotated[str, Field(pattern=SLUG)]] = None


class McpUse(Strict):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")]
    pin: str
    calls: Count
    identities: Opt[list[Literal["person", "service"]]] = None


class Acceptor(Strict):
    login: str
    role: Literal["product-owner", "tech-lead"]
    ref: str
    commit: Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]


class Conformance(Strict):
    register_sha256: Annotated[str, Field(pattern=SHA256)]
    accepted_by: list[Acceptor]


class Model(Strict):
    schema_version: One
    change_id: Annotated[str, Field(pattern=CHANGE_ID)]
    profile: Profile
    enforcement: Literal["github", "harness-fallback"]
    checks: Opt[Literal["none-configured"]] = None
    requested_by: Opt[str] = None
    model_access: Opt[Literal["gateway", "bedrock-oidc", "anthropic-api", "claude-subscription", "bedrock"]] = None
    pr: Pr
    # `oneOf: [object, null]`: required, and null for docs-only plans.
    spec_freeze: SpecFreeze | None
    plan: Plan
    tdd_commits: Opt[list[TddCommit]] = None
    attachments: Opt[list[Attachment]] = None
    verdicts: list[str]
    tests: Tests
    security: Security
    models: list[ModelUse]
    versions: Versions
    approvals: list[Approval]
    cost_usd: Opt[float] = None
    audit_refs: Opt[list[str]] = None
    feature: Opt[Feature] = None
    mcp: Opt[list[McpUse]] = None
    conformance: Opt[Conformance] = None

    @model_validator(mode="after")
    def _regulated(self) -> Self:
        if self.profile == "regulated":
            require(self, "audit_refs", "tdd_commits", because="in the regulated profile")
            if not self.approvals:
                raise PydanticCustomError(
                    "min_items", "approvals must NOT have fewer than 1 items in the regulated profile"
                )
        return self
