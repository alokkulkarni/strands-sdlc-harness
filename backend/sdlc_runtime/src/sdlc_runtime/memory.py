"""`guarded_memory` (SDD §8, §9.6), ported from the M01 spike's ``spikes/m01/memory.py`` (S-15).

Long-term memory lives in a store outside every repository and the run volume, one folder per repository and agent
role (``memory/<repository>/<agent-id>/``). The harness reads and writes it in the worker process, never through the
sandbox. Its extractor (a small model) writes facts straight to the store; there is no write tool, so our store asks
the policy engine about each entry (``decide_memory_write``: deny-secrets, recorded with the entry's SHA-256). A deny,
or an engine that cannot decide, drops the entry. The SDK's default injection XML-escapes each entry, which would
escape the envelope's own tags, so the format puts one envelope around the recalled entries.

A finding the spike recorded: the harness does not forward a ``MemoryManager`` to ``subagent`` delegates, so
delegates recall nothing.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from sdlc_policy.engine import Allow, PolicyEngine, Run
from strands.memory import ExtractionConfig, MemoryEntry, MemoryManager, MemoryStore, ModelExtractor, SearchOptions
from strands.memory.types import Metadata
from strands.models import Model
from strands.storage import LocalFileStorage
from strands.vended_memory_stores.file_memory_store import FileMemoryStore

from sdlc_runtime.envelope import wrap_text

_NAME = re.compile(r"[a-z0-9._-]+")


def _names(value: str, what: str) -> list[str]:
    """``owner/name`` or ``plugin/agent`` as two folder names, lower case (GitHub names ignore case). Anything else is
    refused rather than rewritten, so two different names never land in one folder."""
    parts = value.strip().lower().split("/")
    if len(parts) != 2 or any(not _NAME.fullmatch(part) or part in {".", ".."} for part in parts):
        raise ValueError(f"no memory folder for {what} {value!r}: expected two names of [a-z0-9._-]")
    return parts


def memory_dir(root: Path, repository: str, agent: str) -> Path:
    """``memory/<repository>/<agent-id>/`` under the memory store (SDD §8)."""
    return Path(root).joinpath(*_names(repository, "repository"), *_names(agent, "agent"))


class GuardedStore(MemoryStore):
    """A ``MemoryStore`` around a ``FileMemoryStore``: each write is decided by the policy engine. It subclasses the
    protocol, as Strands asks of explicit stores, and keeps its stub ``add_messages``, which Strands reads as absent:
    ``add`` is the only way in."""

    name: str
    description: str | None
    max_search_results: int | None
    writable: bool
    extraction: ExtractionConfig | bool | None

    def __init__(self, folder: Path, engine: PolicyEngine, run: Run, *, model: Model, source: str) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self._inner = FileMemoryStore(
            name="memory",
            storage=LocalFileStorage(str(folder)).namespace(""),
            writable=True,
            extraction=ExtractionConfig(extractor=ModelExtractor(model=model)),
        )
        self._engine = engine
        self._run = run
        self.source = source
        self.name = "memory"
        self.description = "What earlier runs of this agent role learned about this repository."
        self.max_search_results = None
        self.writable = True
        self.extraction = self._inner.extraction

    async def add(self, content: str, metadata: Metadata | None = None) -> str | None:
        if not isinstance(self._engine.decide_memory_write(content, self._run), Allow):
            return None  # dropped; the decision is already in the run's audit chain
        return await self._inner.add(content, metadata)

    async def search(self, query: str, options: SearchOptions | None = None) -> list[MemoryEntry]:
        return await self._inner.search(query, options)


def guarded_memory(root: Path, repository: str, engine: PolicyEngine, run: Run, *, model: Model) -> MemoryManager:
    """The ``memory=`` option for one run: the folder of its node's repository and its own agent (``run.agent``, the
    identity its writes are audited under), nothing else."""
    store = GuardedStore(
        memory_dir(root, repository, run.agent), engine, run, model=model, source=f"memory:{repository}:{run.agent}"
    )

    def render(context: Any) -> str:
        body = "\n".join(f"- {entry.content}" for entry in context.entries)
        return wrap_text(f"Memory recalled from earlier runs:\n{body}", store.source)

    return MemoryManager(stores=[store], injection={"format": render})


def delete_entries(root: Path, repository: str, agent: str, *, containing: str) -> int:
    """Deletes every entry file holding ``containing`` and returns how many. The maintainer's deletion also appends to
    the repository's memory audit log (``sdlc_state.audit.record_memory_deletion``); the console's caller does both."""
    count = 0
    for path in memory_dir(root, repository, agent).rglob("*.md"):
        if containing in path.read_text(errors="replace"):
            path.unlink()
            count += 1
    return count
