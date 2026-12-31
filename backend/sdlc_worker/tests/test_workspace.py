"""The run's workspace (SDD §6.1 step 3, §6.5, §6.6; REQ-RUN-004, REQ-RUN-007, NFR-015): a git directory of the run's
own on the run volume, fetched from the run's repository; the worktree on the run's branch; the run container, after
removing any the worker lost track of. Its git port commits through the git boundary while the container is frozen
and pushes only the run's branch. A run that goes on stops its container and keeps the worktree and git directory
for its resume; an ended one discards them. Docker is the fake; git is real, with a local bare remote."""

from __future__ import annotations

import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from sdlc_policy.state import PUSHED
from sdlc_tools import ToolError
from sdlc_worker.container import DockerError
from sdlc_worker.git_boundary import GitBoundaryError
from sdlc_worker.run import Pushed
from sdlc_worker.workspace import DockerWorkspace, Remote
from test_container import FakeDocker

BRANCH = "feature/CHG-0001-statements--N02-requirements"


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)  # noqa: S607
    return done.stdout.strip()


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    """A bare repository with the run's branch on it, holding README.md."""
    seed = tmp_path / "seed"
    seed.mkdir()
    git(seed, "init", "-q", "-b", "develop")
    (seed / "README.md").write_text("# app\n")
    git(seed, "add", "README.md")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-q", "-m", "init")
    git(seed, "branch", BRANCH)
    bare = tmp_path / "origin.git"
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(bare))
    return bare


def allow() -> None:
    """The policy's decision, run again under the freeze: here, allowed."""


def workspace(tmp_path: Path, origin: Path, docker: FakeDocker | None = None, **over: Any) -> DockerWorkspace:
    fields: dict[str, Any] = {
        "volume": tmp_path / "volume",
        "remote": Remote.local(origin),
        "image": "sdlc-runner:test",
        "proxy": "egress-proxy",
        "read_only": False,
    }
    return DockerWorkspace(docker or FakeDocker(), **(fields | over))


def test_a_new_run_fetches_its_branch_into_a_git_directory_of_its_own_and_starts_its_container(
    tmp_path: Path, origin: Path
) -> None:
    docker = FakeDocker()
    space = workspace(tmp_path, origin, docker)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    assert prepared.worktree == (tmp_path / "volume" / "worktrees" / "run-1").resolve()
    assert (prepared.worktree / "README.md").read_text() == "# app\n"
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    assert git(tmp_path, f"--git-dir={git_dir}", "symbolic-ref", "HEAD") == f"refs/heads/{BRANCH}"
    assert not (prepared.worktree / ".git").exists()  # the git directory is outside the worktree
    assert prepared.git_dir == git_dir.resolve()  # the policy reads it by name
    base = git(tmp_path, f"--git-dir={git_dir}", "rev-parse", "refs/remotes/origin/develop")
    assert base == git(origin, "rev-parse", "develop")  # the policy's config comes from the base branch
    assert getattr(prepared.sandbox, "container", None) == "sdlc-run-run-1"  # the run container's sandbox
    assert prepared.git is space
    verbs = [c[0] if c[0] != "network" else f"network {c[1]}" for c in docker.calls]
    assert verbs.index("ps") < verbs.index("network create") < verbs.index("run")  # recovered first, then started


def test_a_read_only_agents_worktree_is_mounted_read_only(tmp_path: Path, origin: Path) -> None:
    docker = FakeDocker()
    workspace(tmp_path, origin, docker, read_only=True).prepare({"id": "N09-critic"}, "run-1", BRANCH, "develop")
    run = next(c for c in docker.calls if c[0] == "run")
    mounts = [run[i + 1] for i, a in enumerate(run) if a == "--mount"]
    assert any("target=/workspace" in m and "readonly" in m for m in mounts)


def test_a_push_hands_its_move_to_the_record_before_origin_moves_and_a_failed_record_sends_nothing(
    tmp_path: Path, origin: Path
) -> None:
    """Security review of 7fc6a1f: the move is recorded before the transfer, so a record that fails leaves origin as
    it was and a retry records the move again; a transfer that fails after it leaves a move no reader counts (its
    commits are not in base..reviewedCommit)."""
    space = workspace(tmp_path, origin, FakeDocker())
    tip = git(origin, "rev-parse", BRANCH)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "requirements.md").write_text("# Requirements\n")
    sha = space.commit(["requirements.md"], "docs(spec): the requirements", check=allow)

    def refuse(start: str, to: str) -> None:
        raise OSError("the volume is full")

    with pytest.raises(OSError, match="the volume is full"):
        space.push(refuse)
    assert git(origin, "rev-parse", BRANCH) == tip
    seen: list[tuple[str, str, str]] = []
    assert space.push(lambda start, to: seen.append((start, to, git(origin, "rev-parse", BRANCH)))) == Pushed(
        BRANCH, tip, sha
    )
    assert seen == [(tip, sha, tip)] and git(origin, "rev-parse", BRANCH) == sha


def test_a_commit_is_made_through_the_git_boundary_while_the_container_is_frozen_and_push_sends_only_its_branch(
    tmp_path: Path, origin: Path
) -> None:
    docker = FakeDocker()
    space = workspace(tmp_path, origin, docker)
    develop = git(origin, "rev-parse", "develop")
    tip = git(origin, "rev-parse", BRANCH)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "requirements.md").write_text("# Requirements\n")
    before = len(docker.calls)
    sha = space.commit(["requirements.md"], "docs(spec): the requirements", check=allow)
    assert [c[0] for c in docker.calls[before:]] == ["pause", "unpause"]
    assert git(origin, "rev-parse", BRANCH) != sha  # nothing reaches the repository before the push
    assert space.push() == Pushed(BRANCH, tip, sha)  # the move the hook records take: the tip it went on, what it sent
    assert git(origin, "rev-parse", BRANCH) == sha
    assert git(origin, "log", "-1", "--format=%s", BRANCH) == "docs(spec): the requirements"
    assert git(origin, "log", "-1", "--format=%(trailers:key=Harness-Node,valueonly)", BRANCH) == "N02-requirements"
    assert git(origin, "rev-parse", "develop") == develop  # untouched


def test_a_resume_reuses_its_worktree_and_git_directory_without_fetching_again(tmp_path: Path, origin: Path) -> None:
    docker = FakeDocker()
    space = workspace(tmp_path, origin, docker)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "draft.md").write_text("half done\n")
    space.stop()
    assert prepared.worktree.is_dir() and (tmp_path / "volume" / "git" / "run-1.git").is_dir()
    assert ("rm", "--force") == next(c for c in reversed(docker.calls) if c[0] == "rm")[:2]
    git(origin, "branch", "-D", BRANCH)  # a fetch would fail now: the resume must not fetch
    again = workspace(tmp_path, origin, docker).prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    assert (again.worktree / "draft.md").read_text() == "half done\n"


def test_discard_removes_the_container_the_worktree_and_the_git_directory(tmp_path: Path, origin: Path) -> None:
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    space.discard()
    assert not prepared.worktree.exists() and not (tmp_path / "volume" / "git" / "run-1.git").exists()


def test_a_container_that_does_not_start_undoes_a_new_runs_git_directory_and_worktree(
    tmp_path: Path, origin: Path
) -> None:
    space = workspace(tmp_path, origin, FakeDocker(fail={"run": 125}))
    with pytest.raises(DockerError):
        space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    assert not (tmp_path / "volume" / "worktrees" / "run-1").exists()
    assert not (tmp_path / "volume" / "git" / "run-1.git").exists()


def test_a_branch_the_repository_does_not_have_fails_the_prepare_and_leaves_nothing(
    tmp_path: Path, origin: Path
) -> None:
    with pytest.raises(GitBoundaryError, match="fetch"):
        workspace(tmp_path, origin).prepare({"id": "N02-requirements"}, "run-1", "feature/nothing", "develop")
    assert not (tmp_path / "volume" / "git" / "run-1.git").exists()


def test_the_remotes_auth_reaches_only_its_fetch_and_push_and_never_the_git_directory(
    tmp_path: Path, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test-organisation token (SDD §6.4) is git config for one call, in its environment: never argv, never the
    run's git directory, which the container sees."""
    seen: list[tuple[list[str], Mapping[str, str]]] = []
    real = subprocess.run

    def spy(argv: list[str], **kwargs: Any) -> Any:
        seen.append((list(argv), dict(kwargs.get("env") or {})))
        return real(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy)
    remote = Remote(str(origin.resolve()), "file", lambda: {"http.extraHeader": "X-Test: secret-1"})
    space = workspace(tmp_path, origin, remote=remote)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "a.md").write_text("a\n")
    space.commit(["a.md"], "docs: a", check=allow)
    space.push()
    with_auth = [argv for argv, env in seen if any("secret-1" in v for v in env.values())]
    assert {next(a for a in argv if a in ("fetch", "push")) for argv in with_auth} == {"fetch", "push"}
    assert not any("secret-1" in " ".join(argv) for argv, _ in seen)
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    assert "secret-1" not in (git_dir / "config").read_text()
    assert not any("secret-1" in p.read_text(errors="ignore") for p in git_dir.rglob("*") if p.is_file())


def test_a_commit_or_push_that_git_refuses_is_the_tools_error(tmp_path: Path, origin: Path) -> None:
    space = workspace(tmp_path, origin)
    with pytest.raises(ToolError, match="not prepared"):
        space.commit(["a.md"], "docs: a", check=allow)
    space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    with pytest.raises(ToolError, match="git commit failed"):
        space.commit([], "docs: nothing", check=allow)  # nothing staged
    (tmp_path / "volume" / "worktrees" / "run-1" / "a.md").write_text("a\n")
    space.commit(["a.md"], "docs: a", check=allow)
    objects = origin / "objects"
    modes = {p: p.stat().st_mode for p in [objects, *objects.rglob("*")] if p.is_dir()}
    for p in modes:
        p.chmod(0o555)  # the repository takes no objects: the push is refused there
    try:
        with pytest.raises(ToolError, match="git push failed"):
            space.push()
    finally:
        for p, mode in modes.items():
            p.chmod(mode)


def test_a_resume_whose_container_does_not_start_keeps_its_worktree_and_git_directory(
    tmp_path: Path, origin: Path
) -> None:
    space = workspace(tmp_path, origin)
    space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    space.stop()
    space.stop()  # a second stop has nothing to remove
    with pytest.raises(DockerError):
        workspace(tmp_path, origin, FakeDocker(fail={"run": 125})).prepare(
            {"id": "N02-requirements"}, "run-1", BRANCH, "develop"
        )
    assert (tmp_path / "volume" / "worktrees" / "run-1" / "README.md").is_file()
    assert (tmp_path / "volume" / "git" / "run-1.git").is_dir()


def test_a_stop_whose_container_is_still_there_raises_and_the_next_stop_tries_again(
    tmp_path: Path, origin: Path
) -> None:
    """Security review 2026-12-29: the workspace forgets its container only once it is gone, so the discard at the
    run's end removes what an earlier stop could not."""
    from test_container import Removing

    docker = Removing(stays=True)
    space = workspace(tmp_path, origin, docker)
    space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    docker.out["ps"] = "ctr-id\n"
    with pytest.raises(DockerError, match="still there"):
        space.stop()
    docker.stays = False
    space.discard()
    assert [c[:2] for c in docker.calls].count(("rm", "--force")) == 2
    assert not (tmp_path / "volume" / "worktrees" / "run-1").exists()


def test_discard_or_stop_before_a_prepare_removes_nothing(
    tmp_path: Path, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI's working directory is the person's repository: an unprepared workspace names no folder to remove."""
    keep = tmp_path / "keep.txt"
    keep.write_text("mine\n")
    monkeypatch.chdir(tmp_path)
    space = workspace(tmp_path, origin)
    space.stop()
    space.discard()
    assert keep.read_text() == "mine\n"


def test_a_prepare_killed_before_it_finished_is_redone_never_resumed(tmp_path: Path, origin: Path) -> None:
    """Only a prepare that checked out its branch marks the git directory; one without the mark is made again."""
    half = tmp_path / "volume" / "git" / "run-1.git"
    half.mkdir(parents=True)
    (tmp_path / "volume" / "worktrees" / "run-1").mkdir(parents=True)
    prepared = workspace(tmp_path, origin).prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    assert (prepared.worktree / "README.md").read_text() == "# app\n"


@pytest.mark.parametrize("bad", ["../escape", "a/b", "", "-x"])
def test_a_run_id_that_names_no_folder_of_its_own_is_refused_before_anything_is_made(
    tmp_path: Path, origin: Path, bad: str
) -> None:
    with pytest.raises(DockerError, match="no Docker name"):
        workspace(tmp_path, origin).prepare({"id": "N02-requirements"}, bad, BRANCH, "develop")
    assert not (tmp_path / "volume").exists()


def staged(tmp_path: Path) -> str:
    return git(tmp_path, f"--git-dir={tmp_path / 'volume' / 'git' / 'run-1.git'}", "diff", "--cached", "--name-only")


def head(tmp_path: Path) -> str:
    return git(tmp_path, f"--git-dir={tmp_path / 'volume' / 'git' / 'run-1.git'}", "rev-parse", "HEAD")


@dataclass
class LateWriter(FakeDocker):
    """A background process the agent left running: it rewrites the file just before the container is paused, after
    the policy allowed the commit (security review of 8f10dc8)."""

    target: Path | None = None

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        if args[0] == "pause" and self.target is not None:
            self.target.write_text("AKIA-a-secret\n")
        return super().__call__(*args, check=check)


def test_the_policy_decides_again_on_what_is_staged_while_the_container_is_frozen(tmp_path: Path, origin: Path) -> None:
    """SDD §6.6: staged only after policy has checked them, and the staged diff checked before committing. A refusal
    commits nothing and leaves the index as HEAD has it."""
    docker = LateWriter()
    space = workspace(tmp_path, origin, docker)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    target = prepared.worktree / "requirements.md"
    target.write_text("# Requirements\n")
    docker.target = target
    before = head(tmp_path)
    seen: list[str] = []

    def deny_secrets() -> None:
        seen.append(docker.calls[-1][0])  # the last docker call: the pause
        if "AKIA" in target.read_text():
            raise ValueError("deny-secrets: an access key")

    with pytest.raises(ToolError, match="the policy refused the commit: deny-secrets"):
        space.commit(["requirements.md"], "docs(spec): the requirements", check=deny_secrets)
    assert seen == ["pause"] and docker.calls[-1][0] == "unpause"
    assert head(tmp_path) == before and staged(tmp_path) == ""


def test_what_was_staged_before_a_commit_never_rides_along(tmp_path: Path, origin: Path) -> None:
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "a.md").write_text("a\n")
    (prepared.worktree / "b.md").write_text("b\n")
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    git(prepared.worktree, f"--git-dir={git_dir}", f"--work-tree={prepared.worktree}", "add", "b.md")
    space.commit(["a.md"], "docs: a", check=allow)
    assert git(tmp_path, f"--git-dir={git_dir}", "show", "--name-only", "--format=", "HEAD") == "a.md"
    assert staged(tmp_path) == ""
    with pytest.raises(ToolError, match="git commit failed"):
        space.commit(["a.md"], "docs: again", check=allow)  # nothing changed: git refuses
    assert staged(tmp_path) == ""


def other_clone(tmp_path: Path, origin: Path) -> Path:
    clone = tmp_path / "other"
    git(tmp_path, "clone", "-q", "-b", BRANCH, str(origin), str(clone))
    return clone


def push_from(clone: Path, path: str, text: str, message: str) -> None:
    (clone / path).parent.mkdir(parents=True, exist_ok=True)
    (clone / path).write_text(text)
    git(clone, "add", path)
    git(clone, "-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-q", "-m", message)
    git(clone, "push", "-q", "origin", BRANCH)


def test_a_state_write_that_moved_the_branch_under_the_run_is_rebased_onto_never_forced(
    tmp_path: Path, origin: Path
) -> None:
    """Owner 2026-12-24: in a one-branch plan the heartbeat pushes the plan to the change branch while the run works;
    the push fetches the tip and rebases the run's own commits onto it, under the freeze. Work not yet committed
    stays in the worktree."""
    docker = FakeDocker()
    space = workspace(tmp_path, origin, docker)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "requirements.md").write_text("# Requirements\n")
    space.commit(["requirements.md"], "docs(spec): the requirements", check=allow)
    (prepared.worktree / "draft.md").write_text("not yet\n")
    plan = ".harness/changes/CHG-0001/plan.json"
    push_from(other_clone(tmp_path, origin), plan, '{"lease": 2}\n', "chore(state): heartbeat")
    state = git(origin, "rev-parse", BRANCH)
    before = len(docker.calls)
    pushed = space.push()
    assert pushed == Pushed(BRANCH, state, git(origin, "rev-parse", BRANCH))  # from the state write, never before it
    assert [c[0] for c in docker.calls[before:]] == ["pause", "unpause"]
    assert git(origin, "rev-parse", f"{BRANCH}~1") == state  # the state write kept, the run's commit on top
    assert git(origin, "show", f"{BRANCH}:requirements.md") == "# Requirements"
    assert (prepared.worktree / plan).read_text() == '{"lease": 2}\n'  # the worktree at the rebased HEAD
    assert (prepared.worktree / "draft.md").read_text() == "not yet\n"


def test_commits_that_do_not_rebase_onto_the_moved_branch_refuse_the_push_and_change_nothing(
    tmp_path: Path, origin: Path
) -> None:
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "README.md").write_text("# the run's\n")
    sha = space.commit(["README.md"], "docs: the run's readme", check=allow)
    push_from(other_clone(tmp_path, origin), "README.md", "# someone else's\n", "docs: theirs")
    theirs = git(origin, "rev-parse", BRANCH)
    with pytest.raises(ToolError, match="do not rebase onto"):
        space.push()
    assert git(origin, "rev-parse", BRANCH) == theirs
    assert head(tmp_path) == sha and staged(tmp_path) == ""
    assert (prepared.worktree / "README.md").read_text() == "# the run's\n"


def test_the_real_policy_allows_a_writers_commit_and_push_in_the_runs_workspace(tmp_path: Path, origin: Path) -> None:
    """The integration probe of 2026-12-24: with only the run's branch in its git directory, every commit and push
    was denied (the base branch's config could not be read). The engine, the bundle and every rule, as the run has
    them."""
    from sdlc_policy import rules
    from sdlc_policy.audit import MemorySink
    from sdlc_policy.compile import compile_bundle
    from sdlc_policy.engine import Allow, Call, PolicyEngine, Run
    from sdlc_policy.repo_state import RepoState
    from test_repo_state import NOW, REPO, planned

    node = "feature/CHG-0001-x--N01-api"
    git(origin, "branch", node, "develop")
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N01-api"}, "run-1", node, "develop")
    (prepared.worktree / "docs").mkdir()
    (prepared.worktree / "docs" / "a.md").write_text("a line of prose\n")
    changes = tmp_path / "changes"
    changes.mkdir()
    state = RepoState(
        prepared.worktree, git_dir=prepared.git_dir, plan=planned("develop"), changes=lambda: changes, now=lambda: NOW
    )
    engine = PolicyEngine(compile_bundle(REPO), sink=MemorySink(), rules=rules.RULES, state=lambda run: state)
    java = Run("run-1", "sdlc-backend/java-engineer", "core", "lite", node, "", "CHG-0001", "N01-api")
    assert engine.decide(Call("commit", {"paths": ["docs/a.md"], "message": "docs: a"}), java) == Allow()
    assert engine.decide(Call("push", {}), java) == Allow()
    # critic M1, end to end: the ref the worker writes is the one the policy reads
    assert state.unpushed() == 0 and not space.unpushed()
    space.commit(["docs/a.md"], "docs: a", check=allow)
    assert state.unpushed() == 1 and space.unpushed()
    space.push()
    assert state.unpushed() == 0 and not space.unpushed()


def test_a_count_that_cannot_be_read_is_taken_as_unpushed(tmp_path: Path, origin: Path) -> None:
    """The worker keeps a workspace it cannot prove has nothing unpushed (critic M1, owner 2026-12-29)."""
    space = workspace(tmp_path, origin)
    space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    git(tmp_path / "volume" / "git" / "run-1.git", "update-ref", "-d", "refs/harness/pushed")
    assert space.unpushed()
    assert workspace(tmp_path / "unprepared", origin).unpushed() is False  # nothing prepared: nothing to keep


def test_a_message_that_names_a_node_itself_is_refused(tmp_path: Path, origin: Path) -> None:
    """The worker writes the node's `Harness-Node` line (carried: a node's commits carry it, pr_levels); a line the
    agent wrote could credit its commit to another node."""
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "a.md").write_text("a\n")
    before = head(tmp_path)
    with pytest.raises(ToolError, match="Harness-Node"):
        space.commit(["a.md"], "docs: a\n\nHarness-Node: N09-other", check=allow)
    assert head(tmp_path) == before and staged(tmp_path) == ""


def test_a_resume_after_a_worker_died_mid_rebase_clears_it_and_keeps_the_work(tmp_path: Path, origin: Path) -> None:
    """A worker killed inside push's rebase leaves the rebase and its autostash in the kept git directory: the resume's
    prepare aborts it, so the run's work and later pushes are as they were (advisor 2026-12-24)."""
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "README.md").write_text("# the run's\n")
    sha = space.commit(["README.md"], "docs: the run's readme", check=allow)
    (prepared.worktree / "draft.md").write_text("not yet\n")
    push_from(other_clone(tmp_path, origin), "README.md", "# someone else's\n", "docs: theirs")
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    real = [f"--git-dir={git_dir}", f"--work-tree={prepared.worktree}"]
    git(tmp_path, *real, "fetch", "-q", str(origin), f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    done = subprocess.run(
        ["git", *real, "-c", "user.name=t", "-c", "user.email=t@invalid", "rebase", "--autostash", f"origin/{BRANCH}"],  # noqa: S607
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode != 0 and (git_dir / "rebase-merge").is_dir()  # stopped at the conflict, as a kill leaves it
    space.stop()
    watching = Watching(git_dir=git_dir)
    workspace(tmp_path, origin, watching).prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    assert watching.seen and all(watching.seen)  # recover's listings came before the abort
    assert not (git_dir / "rebase-merge").exists() and head(tmp_path) == sha
    assert (prepared.worktree / "README.md").read_text() == "# the run's\n"
    assert (prepared.worktree / "draft.md").read_text() == "not yet\n"


def test_the_pushs_rebase_runs_no_hook_planted_in_the_runs_git_directory(tmp_path: Path, origin: Path) -> None:
    """SDD §6.6's planted-hook cases, for the rebase the push runs: `pre-rebase` and `post-rewrite` in the git
    directory's hooks, with a positive control that plain git runs them."""
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    marker = tmp_path / "ran"
    for name in ("pre-rebase", "post-rewrite"):
        hook = git_dir / "hooks" / name
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f"#!/bin/sh\necho {name} >> {marker}\n")
        hook.chmod(0o755)
    (prepared.worktree / "a.md").write_text("a\n")
    space.commit(["a.md"], "docs: a", check=allow)
    push_from(other_clone(tmp_path, origin), "b.md", "b\n", "docs: b")
    space.push()
    assert not marker.exists()
    control = tmp_path / "control"
    git(tmp_path, "clone", "-q", "-b", BRANCH, str(origin), str(control))
    (control / ".git" / "hooks").mkdir(exist_ok=True)
    (control / ".git" / "hooks" / "pre-rebase").write_text(f"#!/bin/sh\necho pre-rebase >> {marker}\n")
    (control / ".git" / "hooks" / "pre-rebase").chmod(0o755)
    git(control, "-c", "user.name=t", "-c", "user.email=t@invalid", "rebase", "-q", "--force-rebase", "HEAD~1")
    assert marker.read_text() == "pre-rebase\n"  # the positive control: plain git runs it


@pytest.mark.parametrize(
    "message",
    [
        "docs: a\n\nHarness-Node: N09-other\r\r",  # git's cleanup strips the \r: the line would name N09
        "docs: a\n\nHarness-Node: N09-other\r ",
        "docs: a\rHarness-Node: N09-other",
        "docs: a\x00",
        "docs: a\x1b[2J",
    ],
)
def test_a_message_with_a_control_character_is_refused(tmp_path: Path, origin: Path, message: str) -> None:
    """Security review of 0ca6036: the message git records must be the message checked; only newline and tab pass."""
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "a.md").write_text("a\n")
    before = head(tmp_path)
    with pytest.raises(ToolError, match=r"control character|Harness-Node"):
        space.commit(["a.md"], message, check=allow)
    assert head(tmp_path) == before


@dataclass
class Watching(FakeDocker):
    """Records, at each `ps`, whether the kept git directory still held the rebase: the abort waits for recover."""

    git_dir: Path | None = None
    seen: list[bool] = field(default_factory=list)

    def __call__(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        if args[0] == "ps" and self.git_dir is not None:
            self.seen.append((self.git_dir / "rebase-merge").is_dir())
        return super().__call__(*args, check=check)


def test_a_rebase_left_that_git_cannot_abort_fails_the_resume(tmp_path: Path, origin: Path) -> None:
    space = workspace(tmp_path, origin)
    space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    space.stop()
    (tmp_path / "volume" / "git" / "run-1.git" / "rebase-apply").write_text("not a rebase\n")  # a file, not its folder
    with pytest.raises(GitBoundaryError, match="rebase --abort failed"):
        workspace(tmp_path, origin).prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")


CODE_INTEL = ("--user", "10001:10001", "--workdir", "/workspace", "sdlc-run-run-1")
DOCKER_ENV = ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY")


def test_a_writable_runs_code_intel_builds_its_graph_as_the_run_user_then_serves_from_its_container(
    tmp_path: Path, origin: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SDD §6.8 (owner 2026-12-25): `extract` first, in the run's container as the run user, then the server over
    `docker exec -i` from the worktree, its root. The host's `docker` gets only what reaches the daemon: the MCP
    client gives a child a short safe environment, and nothing of the worker's own (no gateway key) is added."""
    for name in DOCKER_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DOCKER_HOST", "unix:///run/test-docker.sock")
    monkeypatch.setenv("LITELLM_PROXY_API_KEY", "placeholder-not-for-the-server")
    docker = FakeDocker()
    prepared = workspace(tmp_path, origin, docker).prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    assert prepared.code_intel is not None
    before = len(docker.calls)
    server = prepared.code_intel()
    assert docker.calls[before:] == [("exec", *CODE_INTEL, "code-intel-extract")]
    assert server == {
        "command": "/usr/local/bin/docker",
        "args": ["exec", "-i", *CODE_INTEL, "harness-code-intel-mcp"],
        "env": {"DOCKER_HOST": "unix:///run/test-docker.sock"},
    }


def test_what_code_intel_builds_stays_in_the_worktrees_status_for_the_policy_to_judge(
    tmp_path: Path, origin: Path
) -> None:
    """`extract` writes `.harness/re/`, where brownfield nodes' outputs also live (graph.jsonl, inventory.json…). The
    run's git directory hides none of it: `spec-integrity` judges a commit by the files `git status` lists, so a
    commit naming one is denied there (no agent writes under `.harness/`), never allowed and then failed by git."""
    prepared = workspace(tmp_path, origin).prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    assert prepared.code_intel is not None
    prepared.code_intel()
    (prepared.worktree / ".harness" / "re").mkdir(parents=True)
    for name in ("graph.jsonl", "inventory.json"):
        (prepared.worktree / ".harness" / "re" / name).write_text("{}\n")
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    status = git(tmp_path, f"--git-dir={git_dir}", f"--work-tree={prepared.worktree}", "status", "--porcelain", "-uall")
    assert status.splitlines() == ["?? .harness/re/graph.jsonl", "?? .harness/re/inventory.json"]


def test_a_graph_that_cannot_be_built_raises(tmp_path: Path, origin: Path) -> None:
    """A required server's failure fails the run (owner 2026-12-25): the run never starts without its graph."""
    docker = FakeDocker()
    prepared = workspace(tmp_path, origin, docker).prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    docker.fail["exec"] = 1
    assert prepared.code_intel is not None
    with pytest.raises(DockerError):
        prepared.code_intel()


def test_a_read_only_run_has_no_code_intel_to_start(tmp_path: Path, origin: Path) -> None:
    """Writable runs only in M06 (owner 2026-12-25): a read-only mount has nowhere to build the graph."""
    prepared = workspace(tmp_path, origin, read_only=True).prepare(
        {"id": "N02-requirements"}, "run-1", BRANCH, "develop"
    )
    assert prepared.code_intel is None


# --- operation keys (REQ-RUN-015, D-95, ADR-0014 decision 1) --------------------------------------------------------


def test_a_pushs_key_names_its_branch_and_the_runs_head_before_the_fetch_and_rebase(
    tmp_path: Path, origin: Path
) -> None:
    """Neither the key's own state commit nor a moved base changes it (ADR-0014 decision 1)."""
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "requirements.md").write_text("# Requirements\n")
    sha = space.commit(["requirements.md"], "docs(spec): the requirements", check=allow)
    push_from(other_clone(tmp_path, origin), ".harness/run.json", "{}\n", "chore(harness): a state write")
    assert space.push_key() == f"push:{BRANCH}:{sha}"
    pushed = space.push()
    assert pushed.to != sha  # rebased onto the moved branch: the key named the head before
    assert space.push_key() == f"push:{BRANCH}:{pushed.to}"


def test_a_push_that_landed_before_its_result_was_written_is_found_landed_even_with_the_branch_moved_since(
    tmp_path: Path, origin: Path
) -> None:
    """Killed after the push, before its result (and before PUSHED moved): fetched and rebased again, nothing is left
    to push, so the remote head is its result and the run's work counts as pushed."""
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "requirements.md").write_text("# Requirements\n")
    before = git(origin, "rev-parse", BRANCH)
    space.commit(["requirements.md"], "docs(spec): the requirements", check=allow)
    space.push()
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    git(tmp_path, f"--git-dir={git_dir}", "update-ref", PUSHED, before)  # the kill: PUSHED never moved
    push_from(other_clone(tmp_path, origin), ".harness/run.json", "{}\n", "chore(harness): a state write")
    space.stop()
    again = workspace(tmp_path, origin)  # a new worker on the same volume
    again.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    assert again.unpushed()
    assert again.landed() == git(origin, "rev-parse", BRANCH)
    assert not again.unpushed() and head(tmp_path) == git(origin, "rev-parse", BRANCH)


def test_a_push_that_never_sent_is_not_landed_and_its_commits_stay(tmp_path: Path, origin: Path) -> None:
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "requirements.md").write_text("# Requirements\n")
    tip = git(origin, "rev-parse", BRANCH)
    sha = space.commit(["requirements.md"], "docs(spec): the requirements", check=allow)
    assert space.landed() is None
    assert git(origin, "rev-parse", BRANCH) == tip and head(tmp_path) == sha and space.unpushed()


def test_commits_that_do_not_rebase_are_not_landed_and_change_nothing(tmp_path: Path, origin: Path) -> None:
    space = workspace(tmp_path, origin)
    prepared = space.prepare({"id": "N02-requirements"}, "run-1", BRANCH, "develop")
    (prepared.worktree / "README.md").write_text("# the run's\n")
    sha = space.commit(["README.md"], "docs: the run's readme", check=allow)
    push_from(other_clone(tmp_path, origin), "README.md", "# someone else's\n", "docs: theirs")
    assert space.landed() is None
    assert head(tmp_path) == sha and staged(tmp_path) == ""
    assert (prepared.worktree / "README.md").read_text() == "# the run's\n"
