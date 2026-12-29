"""platform: `platform.yaml`, the repos, squads and shared teams of a platform (SDD 12)."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import SLUG, Int, NotBool, One, Opt, Profile, Strict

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


JVM_STACKS = frozenset({"java", "kotlin"})


class Java(Strict):
    """D-71: the JDK a JVM repository's nodes run with, and its build tool (absent: Maven)."""

    version: Annotated[Literal[17, 21, 25], NotBool]
    build: Opt[Literal["maven", "gradle"]] = None


class Toolchains(Strict):
    """D-71: the toolchains a repository's nodes run with; absent, the runner image's default, Temurin 21 with
    Maven."""

    java: Opt[Java] = None

    @model_validator(mode="after")
    def _at_least_one(self) -> Self:
        if not self.model_fields_set:
            raise PydanticCustomError("min_properties", "must have at least 1 property")
        return self


class Repo(Strict):
    name: Slug
    url: str
    default_branch: Opt[str] = None
    stacks: Annotated[list[Stack], Field(min_length=1)]
    provides: Opt[list[str]] = None
    consumes: Opt[list[str]] = None
    shared: Opt[list[str]] = None
    toolchains: Opt[Toolchains] = None

    @model_validator(mode="after")
    def _java_on_a_jvm_stack(self) -> Self:
        if self.toolchains is not None and self.toolchains.java is not None and not JVM_STACKS & set(self.stacks):
            raise PydanticCustomError("contains", "a java toolchain needs a java or kotlin stack")
        return self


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
