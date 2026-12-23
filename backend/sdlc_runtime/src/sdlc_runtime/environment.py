"""`DataEnvironment` (SDD §6.2, §9.6), ported from the M01 spike's ``spikes/m01/environment.py`` (S-01).

The harness's default ``environment`` plugin puts the product's ``AGENTS.md`` inside a ``<system-reminder>``, outside
any envelope, so the repository's own text would reach the model with the weight of a system reminder. This plugin
keeps the reminder to facts the worker can vouch for (platform, working folder, date) and puts ``AGENTS.md`` in an
untrusted-data envelope with a fresh nonce (D-66). Reads go through the agent's sandbox, as the default's do. The
builder passes ``builtin_plugins=[]``, which drops only the default ``environment`` plugin; every other default stays.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from strands import Agent
from strands.plugins import Plugin
from strands.vended_plugins.context_injector import ContextInjector, InjectionContext

from sdlc_runtime.envelope import wrap_text

AGENTS_MD_CAP = 16_000


def _fact(value: str) -> str:
    """Values read from the sandbox go into the reminder only as plain path-like text: no newlines, no markup."""
    return re.sub(r"[^A-Za-z0-9_.:/ -]", "_", value)[:200]


def render_environment(*, platform: str, cwd: str, agents_md: str | None) -> str:
    platform, cwd = _fact(platform), _fact(cwd)
    today = date.today().isoformat()
    facts = f"<environment>\nPlatform: {platform}\nDate: {today}\nWorking directory: {cwd}\n</environment>"
    sections = [f"<system-reminder>\n{facts}\n</system-reminder>"]
    if agents_md:
        sections.append(wrap_text(agents_md[:AGENTS_MD_CAP], f"repo:{cwd}/AGENTS.md"))
    return "\n\n".join(sections)


async def _probe(agent: Agent, command: str) -> str:
    result = await agent.sandbox.execute(command, timeout=10)
    return result.stdout.strip() if result.exit_code == 0 else ""


class DataEnvironment(Plugin):
    """The environment facts and the wrapped ``AGENTS.md``, read once per agent and injected before each user turn."""

    name = "sdlc:environment"

    def init_agent(self, agent: Agent) -> None:
        memo: dict[str, Any] = {}

        async def render(_context: InjectionContext) -> str | None:
            # a symlinked AGENTS.md is not followed: in local mode it could name any host file
            if "text" not in memo:
                cwd = await _probe(agent, 'echo "$PWD"')
                platform = await _probe(agent, "uname -s")
                read = f"test ! -L AGENTS.md && test -f AGENTS.md && head -c {AGENTS_MD_CAP} AGENTS.md"
                agents_md = await _probe(agent, read)
                memo["text"] = render_environment(platform=platform, cwd=cwd, agents_md=agents_md or None)
            return str(memo["text"])

        ContextInjector(render, name=f"{self.name}:injector", trigger="userTurn").init_agent(agent)
