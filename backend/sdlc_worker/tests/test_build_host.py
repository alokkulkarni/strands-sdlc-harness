"""A macOS node's workspace (SDD §6.5, REQ-RUN-005; D-62, D-86, D-89, D-100, D-101). A node whose repository's
`stacks` include `swift` runs its shell and file tools as a run user of its own on a build host. On M07's Linux
stand-in the worker starts one build host container per run (D-101): the run container's limits, network and
recovery, root inside to run the helper, no mount, no listening sshd; the worker reads the new host key through
Docker, pins it for the run, and reaches the container's sshd through `docker exec`. The worktree and git directory
stay on the run volume as for any run; the helper copies them in, and copies back only what a commit names, the whole
worktree before a push and at a pause, never a link, a device or a `.git` path. Docker and the helper are fakes here;
git is real, with a local bare remote. The helper and sshd themselves are `test_build_host_docker.py`'s."""

from __future__ import annotations

import io
import subprocess
import tarfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from sdlc_runtime.sandbox import PinnedSshSandbox
from sdlc_tools import ToolError
from sdlc_worker.build_host import (
    HELPER,
    HOST_CAPS,
    PID_HEADROOM,
    BuildHostError,
    BuildHostWorkspace,
    RunUsers,
    _check_members,
    _run,
    host_args,
    needs_macos,
    pack_tree,
    read_host_key,
    unpack_back,
    wait_ready,
)
from sdlc_worker.container import Limits, RunSpec
from sdlc_worker.workspace import Remote
from test_container import FakeDocker, flag
from test_workspace import BRANCH, allow, git

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLEEXAMPLE"
USER = "sdlc-r-0123456789abcdef0123"


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    """A bare repository with the run's branch on it, holding README.md (test_workspace's)."""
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


# --- which nodes ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("repo", "macos"),
    [
        ({"name": "ios", "stacks": ["swift"]}, True),
        ({"name": "app", "stacks": ["kotlin", "swift"]}, True),
        ({"name": "rn", "stacks": ["react-native"]}, False),
        ({"name": "api", "stacks": ["java"]}, False),
        ({"name": "bare"}, False),
    ],
)
def test_a_node_needs_macos_when_its_repositorys_stacks_include_swift(repo: dict[str, Any], macos: bool) -> None:
    assert needs_macos(repo) is macos


# --- the build host container ---------------------------------------------------------------------------------------


def host_spec(tmp_path: Path, **changes: Any) -> RunSpec:
    (tmp_path / "worktree").mkdir(exist_ok=True)
    (tmp_path / "run.git").mkdir(exist_ok=True)
    base: dict[str, Any] = {
        "run_id": "RUN-1",
        "image": "sdlc-build-host:test",
        "worktree": tmp_path / "worktree",
        "git_dir": tmp_path / "run.git",
        "read_only": False,
        "proxy": "egress-proxy",
    }
    return RunSpec(**(base | changes))


def test_the_host_container_has_the_run_containers_isolation_and_only_what_sshd_and_the_helper_need(
    tmp_path: Path,
) -> None:
    args = host_args(host_spec(tmp_path, limits=Limits(cpus="1", memory="2g", pids=512)), "inst-1")
    assert flag(args, "--name") == ["sdlc-run-RUN-1"] and flag(args, "--network") == ["sdlc-net-RUN-1"]
    assert flag(args, "--label") == ["sdlc.run=RUN-1", "sdlc.instance=inst-1"]
    assert flag(args, "--cap-drop") == ["ALL"]
    assert flag(args, "--cap-add") == list(HOST_CAPS)
    assert set(HOST_CAPS) == {
        "CHOWN",
        "DAC_OVERRIDE",
        "FOWNER",
        "SETUID",
        "SETGID",
        "KILL",
        "SYS_CHROOT",
        "AUDIT_WRITE",
    }
    assert flag(args, "--security-opt") == ["no-new-privileges"]
    assert (flag(args, "--cpus"), flag(args, "--memory"), flag(args, "--pids-limit")) == (["1"], ["2g"], ["512"])
    assert flag(args, "--memory-swap") == ["2g"]
    assert not flag(args, "--mount") and not flag(args, "--volume") and "-v" not in args  # nothing of the worker's
    assert "--privileged" not in args and "--user" not in args  # root inside, for sshd and the helper
    # an init as PID 1 reaps a run user's orphans: a zombie it left would outlive the helper's kill
    assert "--init" in args
    assert "http_proxy=http://egress-proxy:3128" in flag(args, "--env")
    assert args[-2:] == ["sdlc-build-host:test", "per-run"]  # the entrypoint's mode: host keys, no listening sshd


def test_the_host_key_is_read_through_docker_and_must_be_one_plain_key() -> None:
    docker = FakeDocker(out={"exec": KEY + " root@host\n"})
    assert read_host_key(docker, "sdlc-run-RUN-1") == KEY
    assert docker.calls[-1] == ("exec", "sdlc-run-RUN-1", "cat", "/etc/ssh/ssh_host_ed25519_key.pub")
    for bad in ("", "not a key\n", f"{KEY}\n{KEY}\n"):
        with pytest.raises(BuildHostError):
            read_host_key(FakeDocker(out={"exec": bad}), "sdlc-run-RUN-1")


def test_the_worker_waits_for_the_hosts_keys_and_gives_up_after_its_tries() -> None:
    """The entrypoint makes the host keys just after the start; `/run/sshd`, made after them, says they are there."""
    docker, naps = FakeDocker(), list[float]()
    wait_ready(docker, "sdlc-run-RUN-1", sleep=naps.append)
    assert docker.calls == [("exec", "sdlc-run-RUN-1", "test", "-d", "/run/sshd")] and naps == []
    never = FakeDocker(fail={"exec": 1})
    with pytest.raises(BuildHostError, match="not ready"):
        wait_ready(never, "sdlc-run-RUN-1", tries=3, sleep=naps.append)
    assert len(never.calls) == 3 and naps == [0.2, 0.2]


# --- the helper over docker exec ------------------------------------------------------------------------------------


@dataclass
class Runner:
    """Stands in for `subprocess.run`: records argv and stdin; answers `out` on stdout, `code` as the exit code."""

    calls: list[tuple[list[str], bytes | None]] = field(default_factory=list)
    out: bytes = b""
    code: int = 0

    def __call__(
        self, argv: list[str], *, stdin: bytes | Path | None, stdout: Path | None
    ) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((argv, stdin.read_bytes() if isinstance(stdin, Path) else stdin))
        if stdout is not None:
            stdout.write_bytes(self.out)
            return subprocess.CompletedProcess(argv, self.code, b"", b"refused" if self.code else b"")
        return subprocess.CompletedProcess(argv, self.code, self.out, b"refused" if self.code else b"")


def last(runner: Runner) -> tuple[list[str], bytes | None]:
    """The last call, read through a function: mypy keeps an assert's narrowing of `runner.calls[-1]`."""
    return runner.calls[-1]


def test_the_helper_runs_as_root_in_the_runs_host_container(tmp_path: Path) -> None:
    runner = Runner(out=f"{USER}\n".encode())
    users = RunUsers("/usr/local/bin/docker", "sdlc-run-RUN-1", runner=runner)
    assert users.user("RUN-1") == USER
    assert runner.calls[-1] == (
        ["/usr/local/bin/docker", "exec", "-i", "-u", "root", "sdlc-run-RUN-1", HELPER, "user", "RUN-1"],
        None,
    )
    users.create("RUN-1", 512, KEY)
    assert last(runner) == (
        ["/usr/local/bin/docker", "exec", "-i", "-u", "root", "sdlc-run-RUN-1", HELPER, "create", "RUN-1", "512"],
        f"{KEY}\n".encode(),
    )
    archive = tmp_path / "in.tar"
    archive.write_bytes(b"TAR")
    users.copy_in("RUN-1", "work", archive)
    assert runner.calls[-1][0][-3:] == ["copy-in", "RUN-1", "work"] and runner.calls[-1][1] == b"TAR"
    runner.out = b"BACK"
    users.copy_back("RUN-1", ["src/a.swift", "Package.swift"], tmp_path / "back.tar")
    assert runner.calls[-1][0][-4:] == ["copy-back", "RUN-1", "src/a.swift", "Package.swift"]
    assert (tmp_path / "back.tar").read_bytes() == b"BACK"
    users.kill("RUN-1")
    users.remove("RUN-1")
    assert [c[0][-2] for c in runner.calls[-2:]] == ["kill", "remove"]


def test_a_helper_that_refuses_raises(tmp_path: Path) -> None:
    users = RunUsers("docker", "sdlc-run-RUN-1", runner=Runner(code=2))
    with pytest.raises(BuildHostError, match="refused"):
        users.kill("RUN-1")


def test_a_helper_call_that_hangs_times_out_and_raises() -> None:
    def hangs(argv: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(argv, 600)

    with pytest.raises(BuildHostError, match="timed out"):
        RunUsers("docker", "sdlc-run-RUN-1", runner=hangs).kill("RUN-1")


@pytest.mark.parametrize("folder", ["work/../x", "home", ""])
def test_copy_in_goes_only_to_the_helpers_folders(tmp_path: Path, folder: str) -> None:
    with pytest.raises(BuildHostError):
        RunUsers("docker", "sdlc-run-RUN-1", runner=Runner()).copy_in("RUN-1", folder, tmp_path / "x.tar")  # type: ignore[arg-type]


# --- copying back ---------------------------------------------------------------------------------------------------


def archive(tmp_path: Path, members: Sequence[tarfile.TarInfo | tuple[str, bytes]]) -> Path:
    path = tmp_path / f"back-{len(list(tmp_path.iterdir()))}.tar"
    with tarfile.open(path, "w") as out:
        for member in members:
            if isinstance(member, tarfile.TarInfo):
                out.addfile(member)
            else:
                info = tarfile.TarInfo(member[0])
                info.size = len(member[1])
                out.addfile(info, io.BytesIO(member[1]))
    return path


def link(name: str, target: str, kind: bytes = tarfile.SYMTYPE) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type, info.linkname = kind, target
    return info


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    worktree = tmp_path / "worktree"
    (worktree / "src").mkdir(parents=True)
    (worktree / "src" / "a.swift").write_text("a\n")
    (worktree / "src" / "b.swift").write_text("b\n")
    (worktree / "README.md").write_text("# app\n")
    return worktree


def files(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


def test_named_paths_replace_only_those_and_a_named_path_gone_on_the_host_is_deleted(
    tmp_path: Path, tree: Path
) -> None:
    back = archive(tmp_path, [("src/a.swift", b"a2\n"), ("src/new.swift", b"n\n")])
    unpack_back(back, tree, ["src/a.swift", "src/new.swift", "src/b.swift"], scratch=tmp_path / "scratch")
    assert files(tree) == {"README.md": "# app\n", "src/a.swift": "a2\n", "src/new.swift": "n\n"}


def test_the_whole_tree_replaces_the_worktree(tmp_path: Path, tree: Path) -> None:
    back = archive(tmp_path, [("./src/a.swift", b"a2\n"), ("./Package.swift", b"p\n")])
    unpack_back(back, tree, None, scratch=tmp_path / "scratch")
    assert files(tree) == {"src/a.swift": "a2\n", "Package.swift": "p\n"}


def test_a_link_inside_the_worktree_comes_back_as_a_link(tmp_path: Path, tree: Path) -> None:
    """Git keeps a link as a link; a relative one that stays in the worktree is the repository's, as SwiftPM's and a
    framework's are (the author's reading: tarfile's data filter decides, for the owner at batch 1's end)."""
    back = archive(tmp_path, [("src/a.swift", b"a\n"), link("src/current", "a.swift")])
    unpack_back(back, tree, None, scratch=tmp_path / "scratch")
    assert (tree / "src" / "current").is_symlink() and (tree / "src" / "current").readlink() == Path("a.swift")


@pytest.mark.parametrize(
    "member",
    [
        link("src/a.swift", "/etc/passwd"),
        link("src/up", "../../outside"),
        link("src/a.swift", "README.md", tarfile.LNKTYPE),
        ("/etc/x", b"x"),
        ("../x", b"x"),
        ("src/../../x", b"x"),
        (".git/config", b"[core]\n"),
        ("src/.git/hooks/post-checkout", b"#!/bin/sh\n"),
        ("src/.GIT/config", b"x"),
    ],
    ids=[
        "absolute-link",
        "outward-link",
        "hardlink",
        "absolute",
        "parent",
        "nested-parent",
        "git",
        "nested-git",
        "git-case",
    ],
)
def test_a_copy_back_holding_anything_but_plain_files_in_the_worktree_is_refused_whole(
    tmp_path: Path, tree: Path, member: tarfile.TarInfo | tuple[str, bytes]
) -> None:
    before = files(tree)
    back = archive(tmp_path, [("src/a.swift", b"changed\n"), member])
    with pytest.raises(BuildHostError):
        unpack_back(back, tree, None, scratch=tmp_path / "scratch")
    assert files(tree) == before and not (tmp_path / "x").exists()


@pytest.mark.parametrize(
    "name", ["../x", "/etc/passwd", ".git/config", "src/.Git/hooks/pre-commit", "", "src/../..", ".", "./"]
)
def test_a_named_path_outside_the_worktree_or_in_git_is_refused(tmp_path: Path, tree: Path, name: str) -> None:
    before = files(tree)
    with pytest.raises(BuildHostError):
        unpack_back(archive(tmp_path, []), tree, [name], scratch=tmp_path / "scratch")
    assert files(tree) == before


def test_a_named_path_under_a_link_in_the_worktree_is_refused(tmp_path: Path, tree: Path) -> None:
    """The worktree's own link (`out -> elsewhere`, the repository's) is never followed: on the host the agent can
    make `out` a folder, and a commit of `out/x` would write through the worker's link."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tree / "out").symlink_to(elsewhere)
    back = archive(tmp_path, [("out/x", b"x\n")])
    with pytest.raises(BuildHostError, match="link"):
        unpack_back(back, tree, ["out/x"], scratch=tmp_path / "scratch")
    assert list(elsewhere.iterdir()) == []


def test_a_copy_back_holding_a_path_it_was_not_asked_for_is_refused(tmp_path: Path, tree: Path) -> None:
    back = archive(tmp_path, [("src/a.swift", b"a2\n"), ("README.md", b"swapped\n")])
    with pytest.raises(BuildHostError):
        unpack_back(back, tree, ["src/a.swift"], scratch=tmp_path / "scratch")
    assert files(tree)["README.md"] == "# app\n"


def test_a_link_with_other_members_beneath_it_is_refused_whole(tmp_path: Path, tree: Path) -> None:
    """Placed first, `out -> src` would redirect `out/x` into `src` (security review of 1ced74b)."""
    back = archive(tmp_path, [link("out", "src"), ("out/x", b"x\n")])
    for paths in (["out", "out/x"], None):
        with pytest.raises(BuildHostError, match="beneath a link"):
            unpack_back(back, tree, paths, scratch=tmp_path / "scratch")
    assert not (tree / "out").exists() and not (tree / "src" / "x").exists()


def test_a_copy_back_larger_than_its_cap_is_refused(tmp_path: Path, tree: Path) -> None:
    back = archive(tmp_path, [("src/a.swift", b"a" * 600), ("src/b.swift", b"b" * 600)])
    with pytest.raises(BuildHostError, match="cap"):
        unpack_back(back, tree, None, scratch=tmp_path / "scratch", max_bytes=1000)
    assert files(tree)["src/a.swift"] == "a\n"


def test_the_helpers_output_is_capped_and_its_process_stopped(tmp_path: Path) -> None:
    out = tmp_path / "out.bin"
    done = _run(["sh", "-c", "head -c 5000 /dev/zero; sleep 30"], stdin=None, stdout=out, timeout=20, max_bytes=1000)
    assert done.returncode != 0 and b"cap" in done.stderr and out.stat().st_size <= 1000
    fine = _run(["sh", "-c", "printf ok"], stdin=None, stdout=out, timeout=20, max_bytes=1000)
    assert (fine.returncode, out.read_bytes()) == (0, b"ok")


def test_a_copy_back_with_more_members_than_its_cap_is_refused(tmp_path: Path, tree: Path) -> None:
    back = archive(tmp_path, [(f"src/f{i}", b"") for i in range(5)])
    with pytest.raises(BuildHostError, match="members"):
        unpack_back(back, tree, None, scratch=tmp_path / "scratch", max_members=4)


@pytest.mark.parametrize("kind", ["negative", "sparse"])
def test_a_member_with_a_negative_or_sparse_size_is_refused(kind: str) -> None:
    """Neither comes from the helper's tar; either could hide bytes from the cap (security review of b20dc79)."""
    member = tarfile.TarInfo("src/a.swift")
    if kind == "negative":
        member.size = -1
    else:
        member.sparse = [(0, 1)]  # type: ignore[assignment]  # typeshed has it as bytes; tarfile keeps a list
    with pytest.raises(BuildHostError, match=kind):
        _check_members([member], None, max_bytes=1000, max_members=10)


@pytest.mark.parametrize("name", ["/".join(["d"] * 257), "x" * 4097])
def test_a_member_too_deep_or_too_long_is_refused(name: str) -> None:
    with pytest.raises(BuildHostError, match="too long"):
        _check_members([tarfile.TarInfo(name)], None, max_bytes=1000, max_members=10)


def test_an_extended_header_over_its_cap_is_refused_whole(tmp_path: Path, tree: Path) -> None:
    """tarfile reads a pax or long-name header into memory before any check, and past the first member it ends the
    archive quietly on a bad header, so the bound is ours (security review of 68d496a)."""
    big = tarfile.TarInfo("src/a.swift")
    big.pax_headers = {"comment": "x" * 100_000}
    back = archive(tmp_path, [("README.md", b"r\n"), big])
    before = files(tree)
    with pytest.raises(BuildHostError, match="header"):
        unpack_back(back, tree, None, scratch=tmp_path / "scratch")
    assert files(tree) == before


def test_a_compressed_copy_back_is_refused(tmp_path: Path, tree: Path) -> None:
    """The helper's tar never compresses: a compressed stream could unpack far past the cap (review of e4c82b8)."""
    back = tmp_path / "back.tar.gz"
    with tarfile.open(back, "w:gz") as out:
        info = tarfile.TarInfo("src/a.swift")
        out.addfile(info, io.BytesIO(b""))
    with pytest.raises(BuildHostError):
        unpack_back(back, tree, None, scratch=tmp_path / "scratch")


def test_global_headers_and_a_budget_of_extended_headers_are_enforced(tmp_path: Path, tree: Path) -> None:
    globally = tmp_path / "global.tar"
    with tarfile.open(globally, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": "g"}) as out:
        out.addfile(tarfile.TarInfo("README.md"), io.BytesIO(b""))
    with pytest.raises(BuildHostError, match="global"):
        unpack_back(globally, tree, None, scratch=tmp_path / "scratch")
    many = []
    for i in range(5):
        member = tarfile.TarInfo(f"src/f{i}")
        member.pax_headers = {"comment": "x" * 60_000}
        many.append(member)
    with pytest.raises(BuildHostError, match="extended headers"):
        unpack_back(archive(tmp_path, many), tree, None, scratch=tmp_path / "scratch", max_header_total=200_000)


def test_a_pax_sparse_map_is_refused_before_tarfile_reads_it(tmp_path: Path, tree: Path) -> None:
    """A PAX 1.0 sparse member's map is read from its data, as long as it says (security review of ae3e18f)."""
    sparse = tarfile.TarInfo("src/a.swift")
    sparse.pax_headers = {"GNU.sparse.major": "1", "GNU.sparse.minor": "0", "GNU.sparse.realsize": "10"}
    sparse.size = 512
    back = tmp_path / "sparse.tar"
    with tarfile.open(back, "w", format=tarfile.PAX_FORMAT) as out:
        out.addfile(sparse, io.BytesIO(b"99999999\n".ljust(512, b"0")))
    with pytest.raises(BuildHostError, match="sparse"):
        unpack_back(back, tree, None, scratch=tmp_path / "scratch")


def test_an_extended_header_with_a_negative_size_is_refused(tmp_path: Path, tree: Path) -> None:
    """A base-256 negative size would lower the headers' running total (security review of ae3e18f)."""
    member = tarfile.TarInfo("src/a.swift")
    member.pax_headers = {"comment": "c"}
    raw = bytearray(archive(tmp_path, [("README.md", b"r\n"), member]).read_bytes())
    header = 1024  # README.md's header and its one data block come first
    assert raw[header + 156 : header + 157] == b"x"
    raw[header + 124 : header + 136] = b"\xff" * 12  # base-256: -1
    raw[header + 148 : header + 156] = b" " * 8
    raw[header + 148 : header + 156] = f"{sum(raw[header : header + 512]):06o}\0 ".encode()
    back = tmp_path / "negative.tar"
    back.write_bytes(bytes(raw))
    with pytest.raises(BuildHostError, match="negative"):
        unpack_back(back, tree, None, scratch=tmp_path / "scratch")


def test_the_helpers_error_output_is_kept_to_its_first_64_kib(tmp_path: Path) -> None:
    done = _run(["sh", "-c", "head -c 300000 /dev/zero >&2"], stdin=None, stdout=tmp_path / "o", timeout=20)
    assert len(done.stderr) == 65536


def test_a_device_or_fifo_is_refused(tmp_path: Path, tree: Path) -> None:
    for kind in (tarfile.CHRTYPE, tarfile.FIFOTYPE):
        node = tarfile.TarInfo("src/dev")
        node.type = kind
        with pytest.raises(BuildHostError):
            unpack_back(archive(tmp_path, [node]), tree, None, scratch=tmp_path / "scratch")


def test_pack_tree_archives_the_worktree_without_following_links(tmp_path: Path, tree: Path) -> None:
    (tree / "outside").symlink_to(tmp_path)
    packed = tmp_path / "packed.tar"
    pack_tree(tree, packed)
    with tarfile.open(packed) as out:
        members = {m.name: m for m in out.getmembers()}
    assert {"README.md", "src/a.swift", "src/b.swift"} <= set(members)
    assert members["outside"].issym()  # kept as a link, as git keeps one; its target is not read


# --- the workspace --------------------------------------------------------------------------------------------------


@dataclass
class FakeUsers:
    """The helper over one fake host: `host` is the run user's work folder there, a file's bytes or a link's target
    (`("link", target)`)."""

    host: dict[str, bytes | tuple[str, str]] = field(default_factory=dict)
    calls: list[tuple[str, ...]] = field(default_factory=list)
    fail: set[str] = field(default_factory=set)

    def _check(self, verb: str) -> None:
        if verb in self.fail:
            raise BuildHostError(f"{verb} refused")

    def user(self, run_id: str) -> str:
        return USER

    def create(self, run_id: str, pids: int, public_key: str) -> None:
        self.calls.append(("create", run_id, str(pids)))
        self._check("create")

    def copy_in(self, run_id: str, folder: str, archive: Path) -> None:
        self.calls.append(("copy-in", run_id, folder))
        self._check("copy-in")
        if folder == "work":
            self.host = {}
            with tarfile.open(archive) as tar:
                for m in tar.getmembers():
                    if m.isfile():
                        self.host[m.name] = tar.extractfile(m).read()  # type: ignore[union-attr]
                    elif m.issym():
                        self.host[m.name] = ("link", m.linkname)

    def copy_back(self, run_id: str, paths: Sequence[str] | None, into: Path) -> None:
        self.calls.append(("copy-back", run_id, *(paths or ["."])))
        self._check("copy-back")
        wanted = self.host if not paths else {p: d for p, d in self.host.items() if p in paths}
        with tarfile.open(into, "w") as out:
            for name, data in wanted.items():
                info = tarfile.TarInfo(name)
                if isinstance(data, tuple):
                    info.type, info.linkname = tarfile.SYMTYPE, data[1]
                    out.addfile(info)
                else:
                    info.size = len(data)
                    out.addfile(info, io.BytesIO(data))

    def kill(self, run_id: str) -> None:
        self.calls.append(("kill", run_id))
        self._check("kill")

    def remove(self, run_id: str) -> None:
        self.calls.append(("remove", run_id))


@pytest.fixture
def run_key(tmp_path: Path) -> Path:
    key = tmp_path / "secrets" / "build-host-run"
    key.parent.mkdir()
    key.write_text("PRIVATE\n")
    key.with_suffix(".pub").write_text(KEY + "\n")
    return key


def host_workspace(
    tmp_path: Path, origin: Path, run_key: Path, users: FakeUsers, docker: FakeDocker | None = None, **over: Any
) -> BuildHostWorkspace:
    fields: dict[str, Any] = {
        "volume": tmp_path / "volume",
        "remote": Remote.local(origin),
        "image": "sdlc-build-host:test",
        "proxy": "egress-proxy",
        "read_only": False,
        "run_key": run_key,
        "users": lambda container: users,
    }
    return BuildHostWorkspace(docker or FakeDocker(out={"exec": KEY + "\n"}), **(fields | over))


def test_prepare_starts_the_runs_host_makes_its_user_copies_in_and_pins_its_key(
    tmp_path: Path, origin: Path, run_key: Path
) -> None:
    users, docker = FakeUsers(), FakeDocker(out={"exec": KEY + "\n"})
    space = host_workspace(tmp_path, origin, run_key, users, docker)
    prepared = space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    assert prepared.worktree == (tmp_path / "volume" / "worktrees" / "run-1").resolve()
    run = next(c for c in docker.calls if c[0] == "run")
    assert run[-2:] == ("sdlc-build-host:test", "per-run") and "--mount" not in run
    assert [c[0] for c in users.calls] == ["create", "copy-in", "copy-in"]  # a fresh host and user every prepare
    # the user's process limit leaves the container room for root's docker exec (security review of 1ced74b)
    assert users.calls[0][2] == str(2048 - PID_HEADROOM)
    assert [c[2] for c in users.calls[1:]] == ["work", "git"]
    assert users.host == {"README.md": b"# app\n"}
    sandbox = prepared.sandbox
    assert isinstance(sandbox, PinnedSshSandbox)
    target = sandbox.target
    assert (target.host, target.user, target.host_key, target.identity_file) == ("build-host", USER, KEY, run_key)
    assert target.proxy == ("/usr/local/bin/docker", "exec", "-i", "sdlc-run-run-1", "/usr/sbin/sshd", "-i")
    assert target.known_hosts.read_text() == f"build-host {KEY}\n"  # the proxy ignores the name: one fixed alias
    assert sandbox.working_dir == f"/home/runs/{USER}/work"
    proxy = "http://egress-proxy:3128"  # the run container's environment, which sshd does not pass on
    assert sandbox.env == {
        "http_proxy": proxy,
        "https_proxy": proxy,
        "HTTP_PROXY": proxy,
        "HTTPS_PROXY": proxy,
        "GIT_DIR": f"/home/runs/{USER}/git",
        "GIT_WORK_TREE": f"/home/runs/{USER}/work",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": "*",
    }
    assert prepared.code_intel is None  # never on a build host (SDD §6.5)
    assert prepared.git is space


def test_a_prepare_that_fails_removes_the_host_and_what_it_made(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users = FakeUsers(fail={"copy-in"})
    docker = FakeDocker(out={"exec": KEY + "\n"})
    with pytest.raises(BuildHostError):
        host_workspace(tmp_path, origin, run_key, users, docker).prepare({"id": "N05"}, "run-1", BRANCH, "develop")
    assert ("rm", "--force", "ctr-id") in docker.calls
    assert not (tmp_path / "volume" / "worktrees" / "run-1").exists()


def test_a_commit_copies_back_only_what_it_names_then_commits_it(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    prepared = space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.host |= {"Package.swift": b"// swift-tools-version:5.9\n", "notes.txt": b"not named\n"}
    sha = space.commit(["Package.swift"], "feat(ios): the package", check=allow)
    # the named path back, then the git copy in again, so the agent's git status sees the commit
    assert users.calls[-2:] == [("copy-back", "run-1", "Package.swift"), ("copy-in", "run-1", "git")]
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    assert git(tmp_path, f"--git-dir={git_dir}", "show", "--name-only", "--format=", sha) == "Package.swift"
    assert not (prepared.worktree / "notes.txt").exists()  # only what the commit names comes back


def test_a_commit_of_a_path_deleted_on_the_host_commits_the_deletion(
    tmp_path: Path, origin: Path, run_key: Path
) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    del users.host["README.md"]
    sha = space.commit(["README.md"], "chore: drop the readme", check=allow)
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    shown = git(tmp_path, f"--git-dir={git_dir}", "show", "--name-status", "--format=", sha)
    assert shown == "D\tREADME.md"


def test_a_policy_refusal_commits_nothing(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.host["secret.txt"] = b"AKIA\n"
    git_dir = tmp_path / "volume" / "git" / "run-1.git"
    before = git(tmp_path, f"--git-dir={git_dir}", "rev-parse", "HEAD")

    def deny() -> None:
        raise ValueError("deny-secrets")

    with pytest.raises(ToolError, match="deny-secrets"):
        space.commit(["secret.txt"], "chore: oops", check=deny)
    assert git(tmp_path, f"--git-dir={git_dir}", "rev-parse", "HEAD") == before


def test_a_push_syncs_the_whole_tree_back_first_and_in_again_after(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.host["Package.swift"] = b"p\n"
    space.commit(["Package.swift"], "feat(ios): the package", check=allow)
    users.host["wip.swift"] = b"uncommitted\n"  # work in progress, on the host only
    seed = tmp_path / "other"
    git(tmp_path, "clone", "-q", "-b", BRANCH, str(origin), str(seed))
    (seed / "CHANGELOG.md").write_text("moved\n")
    git(seed, "add", "CHANGELOG.md")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-q", "-m", "base moved")
    git(seed, "push", "-q", "origin", BRANCH)
    calls = len(users.calls)
    pushed = space.push()
    # the host's processes stopped first: the work folder is replaced under them
    assert [c[:3] for c in users.calls[calls:]] == [
        ("kill", "run-1"),
        ("copy-back", "run-1", "."),
        ("copy-in", "run-1", "work"),
        ("copy-in", "run-1", "git"),
    ]
    assert pushed.branch == BRANCH
    assert users.host["CHANGELOG.md"] == b"moved\n"  # the rebased tree is on the host again
    assert users.host["wip.swift"] == b"uncommitted\n"  # and the host's work in progress with it


def test_a_push_reconciled_on_resume_syncs_the_tree_back_first_and_in_again_after(
    tmp_path: Path, origin: Path, run_key: Path
) -> None:
    """ADR-0014 decision 1: the landed check fetches and rebases as a push does, so it takes the host's work back
    first and puts the rebased tree on the host after; a push that landed counts the run's work as pushed."""
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.host["Package.swift"] = b"p\n"
    space.commit(["Package.swift"], "feat(ios): the package", check=allow)
    space.push()
    users.host["wip.swift"] = b"uncommitted\n"
    calls = len(users.calls)
    assert space.landed() == git(origin, "rev-parse", BRANCH)
    assert [c[:3] for c in users.calls[calls:]] == [
        ("kill", "run-1"),
        ("copy-back", "run-1", "."),
        ("copy-in", "run-1", "work"),
        ("copy-in", "run-1", "git"),
    ]
    assert users.host["wip.swift"] == b"uncommitted\n" and not space.unpushed()


def test_a_landed_check_whose_copy_back_fails_is_the_tools_error_and_reads_nothing(
    tmp_path: Path, origin: Path, run_key: Path
) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.fail.add("copy-back")
    with pytest.raises(ToolError):
        space.landed()


def test_a_pause_kills_the_users_processes_copies_back_everything_then_removes_the_host(
    tmp_path: Path, origin: Path, run_key: Path
) -> None:
    users, docker = FakeUsers(), FakeDocker(out={"exec": KEY + "\n"})
    space = host_workspace(tmp_path, origin, run_key, users, docker)
    prepared = space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.host["wip.swift"] = b"uncommitted\n"
    calls = len(users.calls)
    space.stop()
    assert [c[0] for c in users.calls[calls:]] == ["kill", "copy-back"]
    assert (prepared.worktree / "wip.swift").read_text() == "uncommitted\n"  # a resumed run loses nothing
    assert ("rm", "--force", "ctr-id") in docker.calls


def test_a_pause_whose_copy_back_fails_keeps_the_host(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users, docker = FakeUsers(), FakeDocker(out={"exec": KEY + "\n"})
    space = host_workspace(tmp_path, origin, run_key, users, docker)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.fail.add("copy-back")
    with pytest.raises(BuildHostError):
        space.stop()
    assert ("rm", "--force", "ctr-id") not in docker.calls  # its work is only there: kept for the next stop


def test_a_read_only_runs_pause_copies_nothing_back(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users, read_only=True)
    space.prepare({"id": "N05"}, "run-1", BRANCH, "develop")
    calls = len(users.calls)
    space.stop()
    assert [c[0] for c in users.calls[calls:]] == ["kill"]


def test_stop_processes_kills_the_run_users_processes(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    space.stop_processes()
    assert users.calls[-1] == ("kill", "run-1")


def test_discard_removes_the_host_and_the_runs_folders(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users, docker = FakeUsers(), FakeDocker(out={"exec": KEY + "\n"})
    space = host_workspace(tmp_path, origin, run_key, users, docker)
    prepared = space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    space.discard()
    assert ("rm", "--force", "ctr-id") in docker.calls
    assert not prepared.worktree.exists() and not (tmp_path / "volume" / "hosts" / "run-1.known").exists()


def test_a_resumed_run_gets_a_new_host_with_its_work_in_progress(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.host["wip.swift"] = b"uncommitted\n"
    space.stop()
    again = FakeUsers()
    host_workspace(tmp_path, origin, run_key, again).prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    assert again.host == {"README.md": b"# app\n", "wip.swift": b"uncommitted\n"}


def test_a_resume_whose_prepare_fails_keeps_the_runs_work(tmp_path: Path, origin: Path, run_key: Path) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    prepared = space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.host["wip.swift"] = b"uncommitted\n"
    space.stop()
    with pytest.raises(BuildHostError):
        host_workspace(tmp_path, origin, run_key, FakeUsers(fail={"create"})).prepare(
            {"id": "N05-ios"}, "run-1", BRANCH, "develop"
        )
    assert (prepared.worktree / "wip.swift").read_text() == "uncommitted\n"


def test_a_tracked_link_survives_a_pause(tmp_path: Path, origin: Path, run_key: Path) -> None:
    seed = tmp_path / "linked"
    git(tmp_path, "clone", "-q", "-b", BRANCH, str(origin), str(seed))
    (seed / "current").symlink_to("README.md")
    git(seed, "add", "current")
    git(seed, "-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-q", "-m", "a link")
    git(seed, "push", "-q", "origin", BRANCH)
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    prepared = space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    assert users.host["current"] == ("link", "README.md")
    space.stop()
    assert (prepared.worktree / "current").readlink() == Path("README.md")


def test_a_kill_that_fails_falls_back_to_restarting_the_host_from_outside(
    tmp_path: Path, origin: Path, run_key: Path
) -> None:
    """Wall time holds even when the run user has used up the host's processes, so root's exec cannot start."""
    users, docker = FakeUsers(), FakeDocker(out={"exec": KEY + "\n"})
    space = host_workspace(tmp_path, origin, run_key, users, docker)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.fail.add("kill")
    space.stop_processes()
    assert docker.calls[-1] == ("restart", "--time", "0", "sdlc-run-run-1")
    users.host["wip.swift"] = b"uncommitted\n"
    space.stop()
    assert ("restart", "--time", "0", "sdlc-run-run-1") in docker.calls[-6:]
    assert (tmp_path / "volume" / "worktrees" / "run-1" / "wip.swift").exists()  # copied back after the restart


def test_a_commit_of_the_worktree_itself_is_refused(tmp_path: Path, origin: Path, run_key: Path) -> None:
    space = host_workspace(tmp_path, origin, run_key, FakeUsers())
    prepared = space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    with pytest.raises(ToolError, match="worktree itself"):
        space.commit(["."], "chore: everything", check=allow)
    assert (prepared.worktree / "README.md").exists()


def test_a_commit_whose_git_copy_is_not_refreshed_says_it_committed(
    tmp_path: Path, origin: Path, run_key: Path
) -> None:
    users = FakeUsers()
    space = host_workspace(tmp_path, origin, run_key, users)
    space.prepare({"id": "N05-ios"}, "run-1", BRANCH, "develop")
    users.host["Package.swift"] = b"p\n"
    users.fail.add("copy-in")
    with pytest.raises(ToolError, match=r"committed [0-9a-f]{40}"):
        space.commit(["Package.swift"], "feat(ios): the package", check=allow)
