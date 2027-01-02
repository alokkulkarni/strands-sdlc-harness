"""The run's keyed calls (REQ-RUN-015, D-95, ADR-0014 decision 1): each typed-tool call that changes something
outside the run (a push, a PR opened, a node or phase PR merged) writes its operation key, calls, then writes the
call's result, each in a state commit of the run record (`sdlc_state.operations`).

- A key with its result returns it and makes no call.
- An open key (written, no result: a call that failed in a way that could not be reconciled, or a worker killed
  between its key and its result) is reconciled before any call: its effect found is its result; nothing found drops
  the key, audited, and the call writes it afresh.
- A call that raises is reconciled at once the same way, and its error stands when nothing is found. A reconcile that
  itself fails keeps the key open, for the resume.
- Before a resumed run's first turn, `reconcile` takes every open key to its tool's reconciler.

An error writing a key sends nothing; an error reconciling one fails closed (rule 21). A kill is a `BaseException`
nothing here catches: the key stays open and the resume reconciles it, so the call is never repeated.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError
from sdlc_state.operations import Begun, begin_operation, drop_operation, finish_operation, open_operations
from sdlc_tools import ToolError

Result = Mapping[str, Any]
Reconcile = Callable[[], Result | None]


class Keyed(Protocol):
    """A run's keyed calls, as the typed tools' ports make them."""

    def call(self, tool: str, key: str, send: Callable[[], Result], reconcile: Reconcile) -> Result: ...


class Landing(Protocol):
    def landed(self) -> str | None: ...


def pushed(branch: str, sha: str) -> Result:
    """A push's result: the branch's ref and the head it has."""
    return {"ref": f"refs/heads/{branch}", "sha": sha}


def push_reconciler(git: Landing, branch: str) -> Callable[[str], Result | None]:
    """A resumed run's open push key, reconciled by the run's git (`landed`): a key of another branch refuses."""

    def reconcile(key: str) -> Result | None:
        if key.split(":", 2)[1:2] != [branch]:
            raise RefusedError(f"operation key {key} is not a push of this run's branch {branch}")
        sha = git.landed()
        return None if sha is None else pushed(branch, sha)

    return reconcile


class NoOperations:
    """The keyed calls of a run that changes nothing outside it (an eval's)."""

    def call(self, tool: str, key: str, send: Callable[[], Result], reconcile: Reconcile) -> Result:
        raise ToolError(f"this run makes no {tool} call")


class RunOperations:
    """One run's keyed calls on `node_id`, written in the checkout at `root`; `audit` takes each dropped key's record
    (the run's audit chain)."""

    def __init__(
        self,
        root: Path | str,
        node_id: str,
        run_id: str,
        *,
        catalogue: Catalogue,
        audit: Callable[[dict[str, Any]], object],
        change: str | None = None,
    ) -> None:
        self.root, self.node_id, self.run_id = root, node_id, run_id
        self.catalogue, self.audit, self.change = catalogue, audit, change

    def call(self, tool: str, key: str, send: Callable[[], Result], reconcile: Reconcile) -> Result:
        """`send`'s result under `key`, sent at most once across the run's resumes."""
        begun = self._begin(tool, key)
        if begun.result is not None:
            return begun.result
        if begun.open:  # its call may have gone out: what it did decides, before any call
            try:
                found = reconcile()
            except Exception as error:
                raise ToolError(f"did not {tool}: its open operation key could not be reconciled: {error}") from None
            if found is not None:
                self._finish(tool, key, found)
                return found
            self._drop(tool, key, "nothing found")
            again = self._begin(tool, key)  # written afresh
            if again.result is not None:  # pragma: no cover - one writer per run: nothing writes it in between
                return again.result
        try:
            result = send()
        except Exception as error:
            try:
                found = reconcile()
            except Exception:
                raise error  # the call's own error: the key stays open, for the resume  # noqa: B904
            if found is None:
                self._drop(tool, key, "the call did nothing")
                raise
            self._finish(tool, key, found)
            return found
        self._finish(tool, key, result)
        return result

    def reconcile(self, reconcilers: Mapping[str, Callable[[str], Result | None]]) -> None:
        """Every open key, by its tool's reconciler: its effect found is its result, nothing found drops it. A tool
        with no reconciler, or one that fails, refuses (fail closed): the keys stay as they are."""
        for op in open_operations(self.root, self.node_id, self.run_id, change=self.change):
            tool, key = op["tool"], op["key"]
            find = reconcilers.get(tool)
            if find is None:
                raise RefusedError(f"operation key {key} is open and this run has no way to reconcile a {tool} call")
            found = find(key)
            if found is None:
                self._drop(tool, key, "nothing found")
            else:
                finish_operation(
                    self.root, self.node_id, self.run_id, key, found, catalogue=self.catalogue, change=self.change
                )

    def _begin(self, tool: str, key: str) -> Begun:
        try:
            return begin_operation(
                self.root, self.node_id, self.run_id, key, tool, catalogue=self.catalogue, change=self.change
            )
        except Exception as error:
            raise ToolError(f"did not {tool}: its operation key could not be written: {error}") from None

    def _finish(self, tool: str, key: str, result: Result) -> None:
        try:
            finish_operation(
                self.root, self.node_id, self.run_id, key, result, catalogue=self.catalogue, change=self.change
            )
        except Exception as error:
            raise ToolError(
                f"{tool} went out, but its result could not be written ({error}); its key stays open and the run's "
                "resume finds what it did"
            ) from None

    def _drop(self, tool: str, key: str, why: str) -> None:
        drop_operation(self.root, self.node_id, self.run_id, key, why=why, catalogue=self.catalogue, change=self.change)
        self.audit({"event": "operation-dropped", "tool": tool, "key": key, "why": why})
