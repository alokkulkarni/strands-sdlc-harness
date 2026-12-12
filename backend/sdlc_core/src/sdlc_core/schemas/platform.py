"""platform: `platform.yaml`, the repos, squads and shared teams of a platform (SDD 12)."""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import SLUG, Int, One, Opt, Profile, Strict

NAME = "platform"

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


class Repo(Strict):
    name: Slug
    url: str
    default_branch: Opt[str] = None
    stacks: Annotated[list[Stack], Field(min_length=1)]
    provides: Opt[list[str]] = None
    consumes: Opt[list[str]] = None
    shared: Opt[list[str]] = None


class Train(Strict):
    cron: Opt[str] = None
    on_acceptance: Opt[bool] = None


class Release(Strict):
    agents: Annotated[list[Slug], Field(min_length=1)]
    instances: Annotated[Int, Field(ge=1, le=5)]
    approvers: Annotated[list[str], Field(min_length=1)]
    train: Opt[Train] = None


class SharedTeams(Strict):
    release: Release


class Environment(Strict):
    name: str
    aws_account: Opt[Annotated[str, Field(pattern=r"^[0-9]{12}$")]] = None
    azure_subscription: Opt[str] = None
    tier: Literal["dev", "test", "staging", "prod"]


class Concurrency(Strict):
    max_running_nodes: Opt[Annotated[Int, Field(ge=1, le=200)]] = None
    max_active_features: Opt[Annotated[Int, Field(ge=1)]] = None


class Jira(Strict):
    site: Opt[str] = None
    intake_cron: Opt[str] = None


class Model(Strict):
    version: One
    id: Slug
    name: str
    profile: Opt[Profile] = None
    repos: Annotated[list[Repo], Field(min_length=1)]
    squads: Annotated[list[str], Field(min_length=1)]
    shared_teams: SharedTeams
    environments: Opt[list[Environment]] = None
    concurrency: Opt[Concurrency] = None
    state_branch: Opt[str] = None
    jira: Opt[Jira] = None
    coordination_repo: Opt[str] = None
    release_owners: Opt[list[str]] = None
