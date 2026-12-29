"""`build_agent` (SDD §6.2): a node's agent, `create_harness` with its defaults on (D-13, ADR-0010, REQ-RUN-003).

The builder changes only what the run must bind (the model, instructions, typed tools, MCP servers, skills, the
policy plugin, the session and memory folders and the sandbox) and makes three replacements, each from M01:

- the environment plugin, which puts `AGENTS.md` into the prompt raw, by `DataEnvironment` (S-01);
- memory, by `guarded_memory`: our store, per repository and agent, writes through the policy engine (S-15);
- the built-in web tools: `web_search` is off (D-25) and the built-in `web_fetch` is left out, since the worker's
  own fetch takes the egress proxy's web route (§9.6, S-16).

A read-only agent also loses `write` and `edit` (carried REQ-AGT-003). An agent given delegates (the eval host, D-73)
has, in place of the generalist `subagent`, a `subagent` whose presets are those agents, each built as its own run's
agent: the model picks only which. The inputs arrive resolved: the gateway model,
the rendered instructions and the typed tools are built by their own modules.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import version
from pathlib import Path
from typing import Any

from sdlc_core.definitions import LoadedSkill
from sdlc_policy.engine import PolicyEngine, Run
from strands import Agent
from strands.models import Model
from strands.multiagent import AgentSpec, Fixed, Preset
from strands.sandbox import Sandbox
from strands.types.tools import AgentTool
from strands.vended_plugins.skills import Skill
from strands.vended_tools.subagent import make_subagent
from strands_harness import create_harness
from strands_harness.types.agent import BuiltinToolName

from sdlc_runtime.classifier import Classifier
from sdlc_runtime.environment import DataEnvironment
from sdlc_runtime.events import EventRelay
from sdlc_runtime.memory import guarded_memory
from sdlc_runtime.plugin import Limits, PolicyPlugin
from sdlc_runtime.tally import Tallied, Tally

# The harness defaults less the web tools (D-25, §9.6); the plugins add background tasks, context and memory tools.
HARNESS_TOOLS: tuple[BuiltinToolName, ...] = ("shell", "read", "write", "edit", "programmatic_tool_caller", "subagent")
WRITERS: frozenset[str] = frozenset({"write", "edit"})


EXTRACTOR = "harness/bounded"  # the memory extractor's alias (owner 2026-12-23), whose calls the tally names


STRANDS_VERSION = version("strands-agents")  # the run record's strandsVersion (REQ-RUN-002)


def skill_of(skill: LoadedSkill) -> Skill:
    """A parsed SKILL.md as the Skill its agent is given (SDD §6.2, M01 S-08): reviewed harness text, not wrapped."""
    return Skill(name=skill.name, description=str(skill.definition["description"]), instructions=skill.body)


@dataclass(frozen=True)
class NodeAgent:
    """What one node run's agent is built from, resolved by the worker."""

    model: Model
    instructions: str
    engine: PolicyEngine
    run: Run
    alias: str  # `harness/<alias>`, the route the run's spend is tallied under
    sandbox: Sandbox
    session_id: str
    session_dir: Path  # on the run volume, outside every repository
    memory_root: Path  # the memory store, outside every repository and the run volume (§8)
    repository: str  # `owner/name` of the node's repository
    extractor: Model  # the memory extractor's model (`harness/bounded`, owner 2026-12-23)
    limits: Limits  # the node's turn and tool-call limits (SDD §6.7): plan.json's raised ones, else its agent's
    read_only: bool = False
    tools: Sequence[Any] = ()
    skills: Sequence[Skill] = ()
    mcp_servers: Mapping[str, Any] | None = None
    tool_names: Mapping[str, str] = field(default_factory=dict)
    classifier: Classifier | None = None
    tally: Tally | None = None
    relay: EventRelay | None = None  # the turn's progress for a reader (S-09); none: no callback handler
    delegates: Mapping[str, Callable[[], NodeAgent]] | None = None  # the eval host's: agent name, its agent (D-73)
    bind: Callable[[PolicyPlugin], None] | None = None  # given the policy plugin once made (its engine's counts)


def builtin_tools_for(read_only: bool) -> list[BuiltinToolName]:
    return [name for name in HARNESS_TOOLS if not (read_only and name in WRITERS)]


@dataclass(frozen=True)
class Built:
    """A node's agent and the policy plugin it runs under, whose counts and end the worker reads."""

    agent: Agent
    plugin: PolicyPlugin
    relay: EventRelay | None = None
    children: list[Agent] = field(default_factory=list)  # the delegates' agents, in the order the host made them


def delegate_tool(delegates: Mapping[str, Callable[[], NodeAgent]], children: list[Agent]) -> AgentTool:
    """`subagent` with one preset an agent: each built as its own run's agent, its prompt, tools and model its own,
    and kept in `children`, whose calls the turn reports."""

    def builder(spec: AgentSpec) -> Agent:
        name = spec.agent_type or ""
        if name not in delegates:
            raise ValueError(f"no agent {name!r}: choose one of {', '.join(delegates)}")
        child = build(delegates[name]()).agent
        children.append(child)
        return child

    presets = {name: Preset(description=f"the harness's {name} agent") for name in delegates}
    return make_subagent(builder=builder, presets=presets, instructions=Fixed(), tools=Fixed(), model=Fixed())


def build_agent(node: NodeAgent) -> Agent:
    return build(node).agent


def build(node: NodeAgent) -> Built:
    policy = PolicyPlugin(
        node.engine,
        node.run,
        alias=node.alias,
        limits=node.limits,
        tool_names=node.tool_names,
        classifier=node.classifier,
        tally=node.tally,
    )
    if node.bind is not None:
        node.bind(policy)
    extractor = node.extractor if node.tally is None else Tallied(node.extractor, node.tally, node.run, EXTRACTOR)
    builtin = builtin_tools_for(node.read_only)
    tools = list(node.tools)
    children = list[Agent]()
    if node.delegates:
        builtin = [name for name in builtin if name != "subagent"]
        tools.append(delegate_tool(node.delegates, children))
    agent = create_harness(
        model=node.model,
        instructions=node.instructions,
        tools=tools,
        plugins=[policy, DataEnvironment()],
        builtin_plugins=[],  # drops only the default environment plugin; every other default stays (S-01)
        builtin_tools=builtin,
        mcp_servers=dict(node.mcp_servers) if node.mcp_servers else None,
        skills=list(node.skills),  # instances: the default would read skill folders through the sandbox (S-08)
        session={"id": node.session_id, "dir": str(node.session_dir)},
        memory=guarded_memory(node.memory_root, node.repository, node.engine, node.run, model=extractor),
        background_tasks=True,
        interventions=None,  # step 4 of the policy is the plugin's (§9.4, S-18)
        sandbox=node.sandbox,
        callback_handler=node.relay.handler
        if node.relay is not None
        else None,  # None: Strands' default prints to stdout
    )
    return Built(agent, policy, node.relay, children)
