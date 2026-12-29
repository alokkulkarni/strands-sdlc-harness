"""harness-config: the product repo's `.harness/config.yaml`."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import Int, One, Opt, Profile, Strict, Unique, present, require

NAME = "harness-config"

Executor = Literal[
    "claude-code", "claude-code-headless", "copilot-ide", "copilot-cli", "copilot-cloud", "macos-host", "strands"
]
ModelAccess = Literal["gateway", "bedrock-oidc", "anthropic-api", "claude-subscription", "bedrock"]
# `$defs/people`.
People = Annotated[list[str], Field(min_length=1)]

# Model access that bypasses the gateway and its audit: lite profile only.
BYPASS = frozenset({"anthropic-api", "claude-subscription", "bedrock"})


class Marketplace(Strict):
    repo: Opt[str] = None
    channel: Opt[Literal["stable", "next"]] = None
    pin: Opt[str] = None


class Git(Strict):
    integration_branch: Opt[str] = None
    release_branch_prefix: Opt[str] = None
    protected_branches: Opt[Annotated[list[str], Field(min_length=1)]] = None
    state_branch: Opt[str] = None


class Gateway(Strict):
    mode: Opt[Literal["direct", "gateway"]] = None
    url: Opt[str] = None

    @model_validator(mode="after")
    def _url_for_gateway(self) -> Self:
        if self.mode == "gateway":
            require(self, "url", because="when mode is gateway")
        return self


class Models(Strict):
    access: Opt[ModelAccess] = None


class Budgets(Strict):
    per_run_usd: Opt[float] = None
    per_plan_usd: Opt[float] = None
    concurrency: Opt[Annotated[Int, Field(ge=1, le=20)]] = None


class Plan(Strict):
    lease_minutes: Opt[Annotated[Int, Field(ge=1)]] = None
    max_node_minutes: Opt[Annotated[Int, Field(ge=1)]] = None


class Approvers(Strict):
    spec_freeze: Opt[People] = None
    sme_rules: Opt[People] = None
    sme_plan: Opt[People] = None
    pr_approval: Opt[People] = None
    prod_release: Opt[People] = None
    cross_squad: Opt[People] = None


class Security(Strict):
    block_on: Opt[list[Literal["critical", "high", "medium", "low"]]] = None


class Tests(Strict):
    required_projects: Opt[Unique[Annotated[list[Annotated[str, Field(min_length=1)]], Field(min_length=1)]]] = None


class ReverseEngineering(Strict):
    citation_sample_percent: Opt[Annotated[Int, Field(ge=1, le=100)]] = None
    codeql: Opt[bool] = None


class Capabilities(Strict):
    branch_protection: Opt[bool] = None
    environment_reviewers: Opt[bool] = None
    teams: Opt[bool] = None


class GitHub(Strict):
    owner: str
    owner_type: Opt[Literal["user", "organization"]] = None
    capabilities: Opt[Capabilities] = None
    enforcement: Literal["github", "harness-fallback"]
    checks: Opt[Literal["none"]] = None


class PlatformRef(Strict):
    repo: str
    ref: Opt[str] = None
    path: Opt[str] = None


class Model(Strict):
    version: One
    profile: Profile
    marketplace: Opt[Marketplace] = None
    plugins: Annotated[list[str], Field(min_length=1)]
    stacks: Opt[
        list[
            Literal[
                "java",
                "dotnet",
                "swift",
                "kotlin",
                "react",
                "react-native",
                "flutter",
                "cobol",
                "vb6",
                "dotnet-framework",
                "angularjs",
                "other",
            ]
        ]
    ] = None
    executors: list[Executor]
    git: Opt[Git] = None
    gateway: Opt[Gateway] = None
    models: Opt[Models] = None
    budgets: Opt[Budgets] = None
    plan: Opt[Plan] = None
    approvers: Opt[Approvers] = None
    security: Opt[Security] = None
    tests: Opt[Tests] = None
    reverse_engineering: Opt[ReverseEngineering] = None
    github: Opt[GitHub] = None
    platform: Opt[PlatformRef] = None

    @model_validator(mode="after")
    def _regulated(self) -> Self:
        if self.profile != "regulated":
            return self
        if self.models is not None and present(self.models, "access") and self.models.access in BYPASS:
            raise PydanticCustomError(
                "regulated_model_access",
                "models.access '{access}' bypasses the gateway: lite profile only",
                {"access": self.models.access},
            )
        if self.github is not None and present(self.github, "checks"):
            raise PydanticCustomError("regulated_checks", "github.checks 'none' is refused in the regulated profile")
        return self
