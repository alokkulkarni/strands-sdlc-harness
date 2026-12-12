"""squad: `squads/<id>.yaml`, an all-agent team (SDD 12)."""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import JS_DOT, SLUG, Int, Opt, Profile, Strict

NAME = "squad"


Slug = Annotated[str, Field(pattern=SLUG)]

Stack = Literal[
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

Role = Literal["lead", "analyst", "designer", "developer", "tester", "documenter", "reviewer", "brownfield"]

JiraStatus = Literal["analysis", "in-progress", "in-review", "ready-for-release", "released", "blocked"]

ScopeDimension = Literal["projects", "confluenceSpaces", "repos", "accounts", "subscriptions"]

# `$defs/people`: GitHub @user / @org/team, or a Jira account ID prefixed jira:.
People = Annotated[list[str], Field(min_length=1)]


class RosterEntry(Strict):
    agents: Annotated[list[Slug], Field(min_length=1)]
    instances: Annotated[Int, Field(ge=1, le=10)]


class GateOwners(Strict):
    product_owners: People
    tech_leads: People
    smes: Opt[People] = None


class Owned(Strict):
    repo: Slug
    paths: Annotated[list[str], Field(min_length=1)]


class Jira(Strict):
    site: Opt[str] = None
    projects: Annotated[list[Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]+$")]], Field(min_length=1)]
    feature_issue_types: Annotated[list[str], Field(min_length=1)]
    ready_status: str
    label: Opt[str] = None
    status_map: Opt[dict[JiraStatus, str]] = None


class Identities(Strict):
    github_app: Opt[str] = None
    aws_role_arn: Opt[Annotated[str, Field(pattern=f"^arn:aws:iam::[0-9]{{12}}:role/{JS_DOT}+$")]] = None
    azure_client_id: Opt[str] = None
    atlassian_service_account: Opt[str] = None


class Budgets(Strict):
    monthly_usd: Opt[Annotated[float, Field(ge=0)]] = None
    per_feature_usd: Opt[Annotated[float, Field(ge=0)]] = None


class Model(Strict):
    id: Slug
    platform: Slug
    name: str
    mission: Opt[str] = None
    stacks: Opt[list[Stack]] = None
    roster: Annotated[dict[Role, RosterEntry], Field(min_length=1)]
    gate_owners: GateOwners
    owns: Annotated[list[Owned], Field(min_length=1)]
    jira: Opt[Jira] = None
    # Narrowing only (REQ-MCP-002): registry ID → the server's scopeDimensions → values.
    mcp_scope: Opt[dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")], dict[ScopeDimension, list[str]]]] = (
        None
    )
    identities: Opt[Identities] = None
    wip_limit: Annotated[Int, Field(ge=1, le=20)]
    budgets: Opt[Budgets] = None
    profile: Opt[Profile] = None
    operators: Opt[People] = None
