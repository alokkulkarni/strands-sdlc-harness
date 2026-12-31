"""The run's PRs (D-90, REQ-RUN-015, ADR-0014 decision 1): `pr_open` through the squad App's GitHub client, which only
the worker holds (SDD §5).

The run's PR goes from its branch into the branch the plan says, as a draft (`sdlc_state.pr_open`; owner 2026-12-31).
The open is a keyed call, `pr_open:<head>:<base>`: its send finds the run's PR on GitHub or opens it, and its reconcile
finds it. A PR is the run's when GitHub lists it with that head and base, open or merged, from this repository: never a
fork's of a branch of the same name. Both record its number in the plan before they return, so a key with a result
always has its record, wherever a kill falls.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.github import GitHub, PullRequest, origin_repo
from sdlc_state.pr_open import PrTarget, pr_target, record_pr
from sdlc_tools import Opened, ToolError

from sdlc_worker.operations import Keyed, Result


class Opener(GitHub, Protocol):
    """M04's GitHub with the create the worker's App adds."""

    def open_pull_request(
        self, root: Path, *, head: str, base: str, title: str, body: str, draft: bool
    ) -> PullRequest: ...


def _first_line(err: BaseException) -> str:
    return str(err).splitlines()[0] if str(err) else type(err).__name__


class RunPulls:
    """The run's PR port: `open` for `pr_open`; `reconcilers` for the resume's reconcile of its open keys."""

    def __init__(
        self,
        root: Path,
        node_id: str,
        run_id: str,
        *,
        catalogue: Catalogue,
        github: Opener,
        operations: Keyed,
        change: str | None = None,
    ) -> None:
        self._root, self._node, self._run, self._change = root, node_id, run_id, change
        self._catalogue, self._github, self._operations = catalogue, github, operations

    def open(self, title: str, body: str) -> Opened:
        slug = origin_repo(self._root)
        if slug is None:
            raise ToolError("this repository's origin is not on GitHub: the run opens no PR")
        target = self._target()
        if target.recorded is not None:
            return Opened(target.recorded, target.base, self._url(slug, target.recorded))

        def send() -> Result:
            found = self._find(target, slug)
            if found is None:
                try:
                    found = self._github.open_pull_request(
                        self._root, head=target.head, base=target.base, title=title, body=body, draft=True
                    ).number
                except Exception as err:  # whatever the client raises: GitHub's message, never a credential
                    raise ToolError(f"could not open the PR: {_first_line(err)}") from None
            return self._recorded(target, slug, found)

        result = self._operations.call(
            "pr_open", f"pr_open:{target.head}:{target.base}", send, lambda: self._reconciled(target, slug)
        )
        return Opened(int(result["number"]), target.base, str(result["url"]))

    def reconcilers(self) -> dict[str, Callable[[str], Mapping[str, Any] | None]]:
        return {"pr_open": self._reconcile_key}

    def _reconcile_key(self, key: str) -> Result | None:
        slug = origin_repo(self._root)
        if slug is None:
            raise ToolError("this repository's origin is not on GitHub: its PR key cannot be reconciled")
        target = self._target()
        if key != f"pr_open:{target.head}:{target.base}":
            raise ToolError(f"{key} is not this run's PR ({target.head} into {target.base})")
        return self._reconciled(target, slug)

    def _target(self) -> PrTarget:
        try:
            return pr_target(self._root, self._node, self._run, change=self._change)
        except (RefusedError, UsageError) as err:
            raise ToolError(str(err)) from None

    def _find(self, target: PrTarget, slug: str) -> int | None:
        try:
            prs = self._github.pull_requests(self._root)
        except Exception as err:  # whatever the client raises
            raise ToolError(f"could not read the repository's PRs: {_first_line(err)}") from None
        mine = [
            p
            for p in prs
            if (p.head, p.base, p.head_repo) == (target.head, target.base, slug) and p.state in ("open", "merged")
        ]
        mine.sort(key=lambda p: p.state != "open")  # an open PR first
        return mine[0].number if mine else None

    def _reconciled(self, target: PrTarget, slug: str) -> Result | None:
        found = self._find(target, slug)
        return None if found is None else self._recorded(target, slug, found)

    def _recorded(self, target: PrTarget, slug: str, number: int) -> Result:
        try:
            record_pr(self._root, self._node, self._run, target, number, catalogue=self._catalogue, change=self._change)
        except (RefusedError, UsageError) as err:
            raise ToolError(f"PR #{number} is open, but the plan could not record it: {err}") from None
        return {"number": number, "url": self._url(slug, number)}

    @staticmethod
    def _url(slug: str, number: int) -> str:
        return f"https://github.com/{slug}/pull/{number}"
