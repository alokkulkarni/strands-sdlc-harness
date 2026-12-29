"""agent-definition: the frontmatter of `definitions/agents/<plugin>/<agent>.md`, schema version 2 (ADR-0013).

Version 2 (D-42, D-45): `isolation` and `executors`, which served Claude Code and Copilot, are gone, since every
node run is isolated (REQ-RUN-008) and a node's OS comes from its repository (D-62); each agent sets its turn and
tool-call limits (D-56, REQ-RUN-017). A file without `schemaVersion: 2` is refused.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import SLUG, GateId, Int, NotBool, Opt, Strict, Unique, require

NAME = "agent-definition"

MCP_ID = r"^[a-z][a-z0-9-]{1,40}$"

Tool = Literal["Read", "Grep", "Glob", "Edit", "Write", "Bash", "WebFetch", "WebSearch", "Task", "TodoWrite"]


class Gates(Strict):
    produces: Opt[list[GateId]] = None
    must_pass: Opt[list[GateId]] = None


class Limits(Strict):
    """D-56: model calls and tool calls (denied ones included) in one run, counted across resumes."""

    max_turns: Annotated[Int, Field(ge=1)]
    max_tool_calls: Annotated[Int, Field(ge=1)]


class Model(Strict):
    schema_version: Annotated[Literal[2], NotBool]
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{2,40}$")]
    plugin: Literal[
        "sdlc-core",
        "sdlc-design",
        "sdlc-backend",
        "sdlc-web",
        "sdlc-mobile",
        "sdlc-quality",
        "sdlc-release",
        "sdlc-docs",
        "sdlc-reverse",
        "sdlc-modernise",
        "sdlc-platform",
    ]
    display_name: Annotated[str, Field(max_length=60)]
    description: Annotated[str, Field(max_length=300)]
    role: Literal[
        "orchestrator",
        "analyst",
        "author",
        "designer",
        "coder",
        "tester",
        "reviewer",
        "release",
        "documenter",
        "mapper",
    ]
    model: Annotated[str, Field(pattern=r"^harness/[a-z][a-z0-9-]+$")]
    tools: Unique[list[Tool]]
    bash_allow: Opt[list[Annotated[str, Field(min_length=1)]]] = None
    mcp: Opt[Unique[list[Annotated[str, Field(pattern=MCP_ID)]]]] = None
    mcp_optional: Opt[Unique[list[Annotated[str, Field(pattern=MCP_ID)]]]] = None
    skills: Opt[Unique[list[Annotated[str, Field(pattern=SLUG)]]]] = None
    invokes: Opt[Unique[list[str]]] = None
    modes: Opt[Unique[list[Literal["greenfield", "brownfield", "as-is", "migration", "upgrade"]]]] = None
    inputs: list[str]
    outputs: list[str]
    gates: Opt[Gates] = None
    read_only: Opt[bool] = None
    limits: Limits
    version: Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")]

    @model_validator(mode="after")
    def _conditionals(self) -> Self:
        if self.read_only is True and any(tool in ("Edit", "Write") for tool in self.tools):
            raise PydanticCustomError("read_only_writes", "a read-only agent must not have the Edit or Write tool")
        if "Bash" in self.tools:
            require(self, "bash_allow", because="when tools includes Bash")
        if self.invokes and "Task" not in self.tools:
            raise PydanticCustomError("invokes_without_task", "an agent that invokes others must have the Task tool")
        return self
