"""workspace-manifest: `harness.workspace.yaml`."""

from typing import Annotated, Literal

from pydantic import Field

from sdlc_core.schemas._base import SLUG, Opt, Profile, Strict

NAME = "workspace-manifest"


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
    name: Annotated[str, Field(pattern=SLUG)]
    url: str
    # `default: main` is documentation: validation does not apply it.
    default_branch: Opt[str] = None
    stacks: Annotated[list[Stack], Field(min_length=1)]
    path: Opt[str] = None
    provides: Opt[list[str]] = None
    consumes: Opt[list[str]] = None
    profile: Opt[Profile] = None


class Model(Strict):
    workspace: Annotated[str, Field(pattern=SLUG)]
    coordination_repo: Opt[str] = None
    repos: Annotated[list[Repo], Field(min_length=1)]
