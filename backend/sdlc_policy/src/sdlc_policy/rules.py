"""The stateful rules (SDD §9.3; ADR-0005), run in this order after Cedar allows a call. Each takes the call, its run
and the engine's `View`, and returns a deny or None; one that raises denies (fail closed)."""

import posixpath
from collections.abc import Iterable
from typing import TypeGuard

from sdlc_policy import paths
from sdlc_policy.engine import Call, Deny, Rule, Run, View

_FILE_TOOLS = ("read", "write", "edit")  # the built-in tools that name one path
_HARNESS = paths.WORKTREE + "/.harness"


def _places(view: View, path: str) -> list[str | None]:
    """Where a path leads, through its links (`State.resolve`), and where it sits: its directory resolved, then its
    name (a link judged where it points and where it sits; sdlc-harness spec-integrity)."""
    places = [view.state.resolve(path)]
    if path != paths.WORKTREE:
        parent = view.state.resolve(posixpath.dirname(path))
        places.append(None if parent is None else posixpath.join(parent, posixpath.basename(path)))
    return places


def _inside(place: str | None) -> TypeGuard[str]:
    return place is not None and (place == paths.WORKTREE or place.startswith(paths.WORKTREE + "/"))


def checkout_scope(call: Call, run: Run, view: View) -> Deny | None:
    """A file tool's path that leads outside the worktree through a link denies (Cedar judges the path as written).
    The shell is Cedar's and the sandbox's (sdlc-harness checkout-scope does not judge Bash either)."""
    if call.tool not in _FILE_TOOLS:
        return None
    for path in sorted(view.paths):
        if not all(_inside(place) for place in _places(view, path)):
            return Deny(f"{path} leads outside the worktree through a link", "checkout-scope")
    return None


def _written(call: Call, view: View) -> Iterable[str]:
    """The sandbox paths a call writes: a write or edit's path, a commit's paths, a shell line's known targets
    (redirects and output options; a `cp` target is not known)."""
    if call.tool in ("write", "edit", "commit"):
        return sorted(view.paths)
    if call.tool == "shell":
        return sorted(paths.facts(w for segment in view.segments for w in segment.writes).paths)
    return ()


def spec_integrity(call: Call, run: Run, view: View) -> Deny | None:
    """No agent writes under `.harness/` (sdlc_state's alone, D-39), nor a file frozen by an open change, on any branch
    (owner 2026-12-22). Reads are not judged; a freeze record that cannot be read stops every write."""
    frozen = None
    for target in _written(call, view):
        for place in _places(view, target):
            if not _inside(place):
                continue  # outside the worktree: Cedar or checkout-scope denies it
            relative = place[len(paths.WORKTREE) + 1 :]
            if place == _HARNESS or place.startswith(_HARNESS + "/"):
                return Deny(
                    f"{relative or '.harness'} is under .harness/, which only the harness writes", "spec-integrity"
                )
            if frozen is None:
                frozen = view.state.frozen()
            change = frozen.get(relative)
            if change is not None:
                reason = (
                    f"{relative} is frozen by {change}'s spec: agents never edit it; write the new version under "
                    f"docs/proposals/{change}/supersede-<n>/ for a re-freeze"
                )
                return Deny(reason, "spec-integrity")
    return None


RULES: tuple[Rule, ...] = (checkout_scope, spec_integrity)
