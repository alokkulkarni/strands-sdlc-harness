"""A guarded memory store: one folder per repository and agent role, every write through the policy
engine, every recalled entry wrapped as untrusted data (S-15; owner's choice of 2026-12-11).

Passed to the harness as a ``MemoryManager`` (``memory=guarded_memory(...)``) with our own injection
format. The SDK's default format XML-escapes each entry, which would escape the envelope's own tags, so
the format puts one envelope around the recalled entries instead. Cost (a finding): the harness does
not forward a ``MemoryManager`` instance to ``subagent`` delegates, so delegates recall nothing.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from strands.memory import ExtractionConfig, MemoryEntry, MemoryManager, ModelExtractor, SearchOptions
from strands.models import Model
from strands.storage import LocalFileStorage
from strands.vended_memory_stores.file_memory_store import FileMemoryStore

from m01.envelope import wrap
from m01.policy import SpikePolicy


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "_", value.strip().lower()).strip("._") or "_"


def memory_dir(root: Path, repository: str, role: str) -> Path:
    """The folder for one repository and agent role, under the worker's memory volume."""
    return Path(root) / _slug(repository.replace("/", "__")) / _slug(role)


class GuardedStore:
    """A ``MemoryStore`` around a ``FileMemoryStore``: writes are decided by the policy, reads are wrapped."""

    def __init__(self, folder: Path, policy: SpikePolicy, *, model: Model, repository: str, role: str) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self._inner = FileMemoryStore(
            name="memory",
            storage=LocalFileStorage(str(folder)).namespace(""),
            writable=True,
            extraction=ExtractionConfig(extractor=ModelExtractor(model=model)),
        )
        self._policy = policy
        self._source = f"memory:{repository}:{role}"
        self.name = "memory"
        self.description = "What earlier runs of this agent role learned about this repository."
        self.max_search_results = None
        self.writable = True
        self.extraction = self._inner.extraction

    async def add(self, content: str, metadata: Any = None) -> str | None:
        if not self._policy.check_memory_write(content, source=self._source).allowed:
            return None  # denied: the entry is dropped, the decision is already audited
        return await self._inner.add(content, metadata)

    @property
    def source(self) -> str:
        return self._source

    async def search(self, query: str, options: SearchOptions | None = None) -> list[MemoryEntry]:
        return await self._inner.search(query, options)


def guarded_memory(root: Path, repository: str, role: str, policy: SpikePolicy, *, model: Model) -> MemoryManager:
    """The ``memory=`` option for one run."""
    store = GuardedStore(memory_dir(root, repository, role), policy, model=model, repository=repository, role=role)

    def render(context: Any) -> str:
        body = "\n".join(f"- {entry.content}" for entry in context.entries)
        return wrap(f"Memory recalled from earlier runs:\n{body}", store.source)

    return MemoryManager(stores=[store], injection={"format": render})


def delete_entries(root: Path, repository: str, role: str, *, containing: str) -> int:
    """Delete every entry file holding ``containing``; returns how many. (The real deletion also
    appends to the hash-chained memory audit log, SDD §8; that is M04's.)"""
    count = 0
    for path in memory_dir(root, repository, role).rglob("*.md"):
        if containing in path.read_text(errors="replace"):
            path.unlink()
            count += 1
    return count
