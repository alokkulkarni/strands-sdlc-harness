"""`RepoState`: the run state the stateful rules read, from the run's worktree on the host, which the sandbox mounts at
`/workspace` (owner 2026-12-22: the runtime injects the resolver). Reads are lazy: building one does no I/O."""

import json
import os
import posixpath
import re
import stat
import subprocess
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdlc_core.load import parse_yaml

from sdlc_policy.paths import GIT, WORKTREE
from sdlc_policy.state import PUSHED, Branches, Limit, Node, Spend

MAX_LINKS = 40  # as Linux's own limit on links followed in one path
MAX_TEXT = 1024 * 1024  # bytes a commit may record for deny-secrets to read, within its 2 s budget
_ENV = {
    "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
    "HOME": os.devnull,
    "LC_ALL": "C",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_LITERAL_PATHSPECS": "1",
    "GIT_OPTIONAL_LOCKS": "0",
}
_MISSING = object()
_GITHUB_REPO = re.compile(r"(?:^|[/@])github\.com[:/]([^/:\s]+)/([^/\s]+?)(?:\.git)?/?$")  # https:// and git@ URLs
_REFREEZE = re.compile(r"-s[1-9][0-9]*$")  # a re-freeze draft branch, as sdlc_state.branching names it


def _json(path: Path) -> object:
    """A file's JSON, `_MISSING` when there is no file; raises `ValueError` when it does not parse."""
    if not path.is_file():
        return _MISSING
    return json.loads(path.read_text(encoding="utf-8"))


class RepoState:
    def __init__(
        self,
        root: Path | str,
        *,
        git_dir: Path | None = None,
        plan: Callable[[], Mapping[str, Any] | None] = lambda: None,
        squad: Callable[[], Mapping[str, Any] | None] = lambda: None,
        platform: Callable[[], Mapping[str, Any] | None] = lambda: None,
        changes: Callable[[], Path | None] = lambda: None,
        spend: Callable[[], Sequence[Spend]] = tuple,
        limits: Callable[[], Sequence[Limit]] = tuple,
        verdicts: Callable[[], Iterable[str] | None] = lambda: None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """`root` is the run's worktree on the host; `git_dir` the worker's git directory for it, read by name, never
        found by discovery, so a `.git` the agent writes in the worktree is never read (SDD §6.6; None: the worktree's
        own repository, as a checkout outside a run has it). The readers give what the worker holds from the
        coordination repository; None means it cannot be read, and what needs it denies:
        - `plan`, the change's plan (commits and pushes); `squad`, the run's squad file (scoped MCP calls);
        - `platform`, the squad's platform.yaml, which gives its repositories' owners;
        - `changes`, the change records' `.harness/changes` (what is frozen: every write and commit);
        - `spend`, the runtime's spend tallies; `limits`, the run's counts against its limits;
        - `verdicts`, the runs the change's verdicts name."""
        self._root = Path(root)
        self._git_dir = git_dir
        self._limits_reader = limits
        self._plan_reader, self._squad_reader, self._spend_reader, self._now = plan, squad, spend, now
        self._verdicts_reader, self._platform_reader, self._changes_reader = verdicts, platform, changes
        self._committed: dict[tuple[str, ...], dict[str, str]] = {}  # the engine builds one per decision

    def frozen(self) -> dict[str, str]:
        """sdlc-harness spec-integrity's reading of `.harness/changes/*/spec-freeze.json`, from the change records the
        runtime gives, never the worktree's (critic F-4): a record binds its `files` (never its `inputs`) while its
        change's plan is neither complete nor abandoned; a plan it cannot read leaves the record binding; a record it
        cannot read raises."""
        changes = self._changes_reader()
        if changes is None or not changes.is_dir():  # missing is not empty (security review)
            raise ValueError("the change records cannot be read, so what is frozen is unknown")
        found: dict[str, str] = {}
        for folder in sorted(changes.iterdir()):
            try:
                record = _json(folder / "spec-freeze.json")
            except ValueError:
                record = None
            if record is _MISSING:
                continue
            files = record.get("files", {}) if isinstance(record, dict) else None
            if not isinstance(files, dict):
                raise ValueError(
                    f"{folder.name}'s spec-freeze.json cannot be read, so what it freezes is unknown: every write "
                    "waits until it is restored (git restore)"
                )
            try:
                plan = _json(folder / "plan.json")
            except ValueError:
                plan = None
            if isinstance(plan, dict) and plan.get("status") in ("complete", "abandoned"):
                continue
            found.update((name, folder.name) for name in files)
        return found

    def resolve(self, path: str) -> str | None:
        """`State.resolve`, component by component and never normalised first: each `..` applies to what the links
        before it reached; a link's absolute target is read in the sandbox (`/workspace/x` is the worktree's `x`, any
        other is outside); `..` above the worktree is outside."""
        rest = _sandbox(path)
        if rest is None:
            return None
        pending = deque(rest)
        done: list[str] = []
        links = 0
        while pending:
            name = pending.popleft()
            if name == "..":
                if not done:
                    return None
                done.pop()
                continue
            host = self._root.joinpath(*done, name)
            if not host.is_symlink():
                done.append(name)
                continue
            links += 1
            if links > MAX_LINKS:
                raise ValueError(f"{path} leads through links too deep to follow: name the file itself")
            target = os.readlink(host)
            if target.startswith("/"):
                inner = _sandbox(target)
                if inner is None:
                    return None
                done, parts = [], inner
            else:
                parts = [part for part in target.split("/") if part not in ("", ".")]
            pending.extendleft(reversed(parts))
        return posixpath.join(WORKTREE, *done)

    def committed(self, paths: Sequence[str]) -> dict[str, str]:
        """`State.committed`: the files from `git status` (literal pathspecs, submodules ignored), each with its whole
        text read from the worktree, never a patch parsed, so attributes, NUL bytes and headers hide nothing. A link
        records its target, never what it points at: this runs on the host. A file gone from the worktree adds
        nothing. Read once per paths for this reader's decision."""
        key = tuple(paths)
        if key in self._committed:
            return self._committed[key]
        status = self._git(
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--no-renames",
            "--ignore-submodules=all",
            "--",
            *paths,
        )
        entries = [(entry[:2], entry[3:]) for entry in status.split("\0") if entry]
        self._refuse_conversions([name for code, name in entries if "D" not in code])
        data, size = {}, 0
        for code, name in entries:
            data[name] = b"" if "D" in code else self._bytes(name, MAX_TEXT - size)
            size += len(data[name])
            if size > MAX_TEXT:
                raise ValueError(f"the commit records more than {MAX_TEXT} bytes: commit fewer files at once")
        found = {name: _decoded(raw) for name, raw in data.items()}
        self._committed[key] = found
        return found

    def branch(self) -> str | None:
        """`State.branch`."""
        try:
            return self._git("symbolic-ref", "-q", "--short", "HEAD").strip() or None
        except ValueError:
            return None

    def _plan(self) -> Mapping[str, Any]:
        plan = self._plan_reader()
        if not isinstance(plan, Mapping):
            raise ValueError("the plan cannot be read, so who may commit here is unknown")
        return plan

    def branches(self) -> Branches:
        """`State.branches`: `git` in `.harness/config.yaml` as committed on the plan's base branch (origin's when it
        has one), added to the defaults; no config there leaves the defaults."""
        base = self._plan().get("baseBranch")
        if not isinstance(base, str) or not base:
            raise ValueError("the plan names no base branch")
        ref = next((r for r in (f"refs/remotes/origin/{base}", f"refs/heads/{base}") if self._has(r)), None)
        if ref is None:
            raise ValueError(f"the base branch {base} is nowhere in this repository, so its config cannot be read")
        text = self._show(f"{ref}:.harness/config.yaml")
        try:
            config = ({} if text is None else parse_yaml(text)) or {}  # an empty file is no config
        except Exception:
            raise ValueError(f".harness/config.yaml on {base} cannot be read") from None
        settings = (config.get("git") or {}) if isinstance(config, dict) else None
        if not isinstance(settings, dict):
            raise ValueError(f".harness/config.yaml on {base} has no readable git settings")
        listed = settings.get("protectedBranches") or []
        if not isinstance(listed, list) or not all(isinstance(b, str) for b in listed):
            raise ValueError(f"git.protectedBranches on {base} is not a list of branch names")
        protected = {"main", "develop", "release/*", *listed}
        if isinstance(settings.get("integrationBranch"), str):
            protected.add(settings["integrationBranch"])
        if isinstance(settings.get("releaseBranchPrefix"), str):
            protected.add(settings["releaseBranchPrefix"] + "*")
        state = {"harness-state"} | (
            {settings["stateBranch"]} if isinstance(settings.get("stateBranch"), str) else set()
        )
        return Branches(tuple(sorted(protected)), tuple(sorted(state)))

    def statuses(self) -> Mapping[str, str]:
        """`State.statuses`."""
        return {
            n["id"]: n["status"]
            for n in self._plan().get("nodes") or []
            if isinstance(n, Mapping) and isinstance(n.get("id"), str) and isinstance(n.get("status"), str)
        }

    def plan_status(self) -> str:
        """`State.plan_status`."""
        status = self._plan().get("status")
        return status if isinstance(status, str) else ""

    def verdict_runs(self) -> frozenset[str]:
        """`State.verdict_runs`."""
        runs = self._verdicts_reader()
        if runs is None:
            raise ValueError("the change's verdicts cannot be read")
        return frozenset(runs)

    def spend(self) -> Sequence[Spend]:
        """`State.spend`."""
        return tuple(self._spend_reader())

    def limits(self) -> Sequence[Limit]:
        """`State.limits`."""
        return tuple(self._limits_reader())

    def scope(self) -> Mapping[str, Mapping[str, Sequence[str]]]:
        """`State.scope`."""
        squad = self._squad_reader()
        if not isinstance(squad, Mapping):
            raise ValueError("the run's squad file cannot be read, so its mcpScope is unknown")
        scope = squad.get("mcpScope") or {}
        if not isinstance(scope, Mapping) or not all(
            isinstance(dims, Mapping)
            and all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in dims.values())
            for dims in scope.values()
        ):
            raise ValueError("the squad's mcpScope is not server → dimension → values")
        if not any("repos" in dims for dims in scope.values()):
            return scope
        owners = self._repo_owners()
        return {
            server: {dim: [owners(v) for v in vs] if dim == "repos" else vs for dim, vs in dims.items()}
            for server, dims in scope.items()
        }

    def _repo_owners(self) -> Callable[[str], str]:
        """owner/repo for each of the platform's repositories, by the name a squad gives it (owner 2026-12-22)."""
        platform = self._platform_reader()
        repos = platform.get("repos") if isinstance(platform, Mapping) else None
        if not isinstance(repos, list):
            raise ValueError("the platform file cannot be read, so the squad's repos have no owner")
        qualified: dict[str, str | None] = {}
        for entry in repos:
            url = entry.get("url") if isinstance(entry, Mapping) else None
            found = _GITHUB_REPO.search(url) if isinstance(url, str) else None
            if found and isinstance(entry, Mapping) and isinstance(entry.get("name"), str):
                full = f"{found.group(1)}/{found.group(2)}"
                # one name giving two repositories names neither (critic, 5b review)
                qualified[entry["name"]] = full if qualified.get(entry["name"], full) == full else None

        def owner(name: str) -> str:
            full = qualified.get(name)
            if full is None:
                raise ValueError(f"the platform file names no one owner for the squad's repo {name}")
            return full

        return owner

    def node(self, node_id: str) -> Node | None:
        """`State.node`: its branch is the node's own, else the plan's branch with `--<node>` in a three-level plan, or
        the plan's branch itself in a one-branch plan (carried D-48), the branch the worker checks out."""
        plan = self._plan()
        for entry in plan.get("nodes") or []:
            if isinstance(entry, Mapping) and entry.get("id") == node_id:
                claim = entry.get("claim")
                until = claim.get("leaseUntil") if isinstance(claim, Mapping) else None
                live = isinstance(until, str) and datetime.fromisoformat(until) > self._now()
                three = plan.get("branching") == "three-level"
                branch = str(entry.get("branch") or (f"{plan['branch']}--{node_id}" if three else plan["branch"]))
                status = str(entry.get("status"))
                draft = status == "complete" and live and _REFREEZE.search(branch) is not None
                return Node(status, str(entry.get("agent") or ""), branch, live, draft)
        return None

    def unpushed(self) -> int:
        """`State.unpushed`: `git rev-list --count PUSHED..HEAD` in the run's git directory; a ref git cannot read
        raises (fail closed: the worker writes it at every prepare)."""
        if self._git_dir is None:
            return 0
        return int(self._git("rev-list", "--count", f"{PUSHED}..HEAD").strip())

    def _has(self, ref: str) -> bool:
        try:
            self._git("rev-parse", "--verify", "-q", ref)
        except ValueError:
            return False
        return True

    def _show(self, blob: str) -> str | None:
        """A committed file's text, or None when the commit does not have it."""
        if not self._has(blob):
            return None
        return self._git("cat-file", "blob", blob)

    def _refuse_conversions(self, names: Sequence[str]) -> None:
        """Raise for a file git converts on commit (a `filter` or `working-tree-encoding` attribute): what it records
        is not the worktree's text, so it cannot be read here."""
        if not names:
            return
        fields = self._git("check-attr", "-z", "filter", "working-tree-encoding", "--", *names).split("\0")
        for name, attribute, value in zip(fields[0::3], fields[1::3], fields[2::3], strict=False):
            if value not in ("unspecified", "unset"):
                raise ValueError(f"{name} has {attribute}={value}: git converts it on commit, so it cannot be read")

    def _bytes(self, name: str, room: int) -> bytes:
        """A file's bytes as the worktree holds it, read to its end or one byte past `room`, so neither a short read
        nor a multibyte character hides a tail: a link's target; never through a linked directory, never from
        anything but a regular file (opened without following a link or waiting on a pipe)."""
        parts = name.split("/")
        if any(self._root.joinpath(*parts[:i]).is_symlink() for i in range(1, len(parts))):
            raise ValueError(f"{name} is reached through a link")
        file = self._root / name
        if file.is_symlink():
            return os.fsencode(os.readlink(file))
        try:
            fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            raise ValueError(f"{name} is not in the worktree, and git does not call it deleted") from None
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError(f"{name} is not a regular file")
            chunks, size = [], 0
            while size <= room and (chunk := os.read(fd, room + 1 - size)):
                chunks.append(chunk)
                size += len(chunk)
        finally:
            os.close(fd)
        return b"".join(chunks)

    def _git(self, *args: str) -> str:
        """git with nothing from outside the worktree's own repository: no system or global config, hooks off, no
        discovery above the worktree, a minimal environment (the repository's config is the harness's clone, which no
        agent writes)."""
        command = [GIT, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", str(self._root), *args]
        env = {**_ENV, "GIT_CEILING_DIRECTORIES": str(self._root.resolve().parent)}
        if self._git_dir is not None:  # no discovery: the worktree's own .git, if any, is never read
            env |= {"GIT_DIR": str(self._git_dir), "GIT_WORK_TREE": str(self._root)}
        done = subprocess.run(command, capture_output=True, check=False, timeout=10, env=env)  # noqa: S603
        if done.returncode != 0:
            raise ValueError(f"git {args[0]} failed: {os.fsdecode(done.stderr).strip()[:200]}")
        return os.fsdecode(done.stdout)  # bytes as git names files: no newline translation


def _sandbox(path: str) -> list[str] | None:
    """The components after `/workspace` of an absolute sandbox path, as written (`..` kept), or None for any other."""
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if not path.startswith("/") or not parts or parts[0] != WORKTREE.strip("/"):
        return None
    return parts[1:]


def _decoded(data: bytes) -> str:
    """The text deny-secrets scans: UTF-8, and UTF-16 both ways too when the bytes hold a NUL."""
    text = data.decode("utf-8", "replace")
    if b"\0" in data:
        text += "\n" + data.decode("utf-16-le", "replace") + "\n" + data.decode("utf-16-be", "replace")
    return text
