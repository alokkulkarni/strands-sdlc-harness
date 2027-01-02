"""Local mode (SDD §6.4): `sdlc run --node <id> --local` runs the worker in-process, with the same runtime and policy.

Two checkouts: the harness one gives the policy bundle, the agent and skill definitions and the commit they are read
at, the model register and the router's rules; the product one (`root`) gives the plan, the config, the platform and
squad files `sdlc init` wrote, and the person's git for the state writes (D-50). The run's identity is what those
record (M07 makes it real), read by `governance` from outside the change (carried D-35): the base, squad and
requester from the change's record on the state branch, which plan.json must agree with, and the profile its base
branch commits. The memory store keys a repository by GitHub's `owner/name`; a local bare repository has none, so local
mode keys it by the node's repository (else the platform's id), which the platform must declare, and the origin's
path (`memory_key`).

Before anything is written (the claim is the first write) it refuses: a remote that is not one local bare repository
(owner 2026-12-24: test-organisation repositories are M07's), judged by the URLs git itself would fetch from and
push to; the regulated profile, and a config whose profile cannot be read, in the checkout or committed on origin's base
branch; a node's repository the platform does not declare; an agent the definitions do not have once.
A node another run holds is refused by its claim. A paused node is resumed under its run, on its record's model.

One test gateway key, from the environment, for every run: revoking it does nothing, and there is no per-run gateway
budget until M07's key broker (owner 2026-12-24); the run's tally is its budget stop. The key is never printed."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from sdlc_core.definitions import LoadedAgent, load_agents, load_contract, load_skills
from sdlc_core.load import read_data
from sdlc_core.schemas.model_register import Model
from sdlc_policy.compile import Bundle, compile_bundle
from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.governance import governance
from sdlc_state.plan_dag import active_plan
from sdlc_state.plan_write import by_id
from sdlc_state.platform import (
    checkout_profile,
    checkout_reader,
    commit_reader,
    load_platform,
    profile_of,
)
from sdlc_state.run_records import PAUSED, resumable_record
from sdlc_state.sessions import squad_session

from sdlc_worker.build_host import BuildHostWorkspace, needs_macos
from sdlc_worker.compose import Definitions, Gateway, Identity, checkout_readers, compose
from sdlc_worker.container import Docker, DockerCli, toolchain_of
from sdlc_worker.run import Ports, Ran, resume_node, run_node
from sdlc_worker.workspace import DockerWorkspace, Remote

ENV = (
    ("gateway_url", "SDLC_GATEWAY_URL"),
    ("gateway_key", "SDLC_TEST_GATEWAY_KEY"),
    ("image", "SDLC_RUN_IMAGE"),
    ("proxy", "SDLC_EGRESS_PROXY"),
    ("volume", "SDLC_RUN_VOLUME"),
    ("memory_root", "SDLC_MEMORY_ROOT"),
)
OPTIONAL_ENV = (("build_host_image", "SDLC_BUILD_HOST_IMAGE"), ("build_host_run_key", "SDLC_BUILD_HOST_RUN_KEY"))
"""A build host for a node whose repository builds only on macOS (D-62, D-101): its image and the worker's key for
run users, whose `.pub` lies beside it."""
PLATFORM = ".harness/platform.yaml"
_LOCAL = "local mode runs only on a repository whose remote origin is one local bare repository (SDD §6.4)"


@dataclass(frozen=True)
class LocalConfig:
    """The gateway's address and the test key, the run image, the egress proxy's name and the run and memory stores."""

    gateway_url: str
    gateway_key: str = field(repr=False)
    image: str
    proxy: str
    volume: Path
    memory_root: Path
    build_host_image: str | None = None
    build_host_run_key: Path | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> LocalConfig:
        missing = [name for _, name in ENV if not env.get(name)]
        if missing:
            raise UsageError(f"local mode needs {', '.join(missing)} set (see .env.example)")
        values: dict[str, Any] = {key: env[name] for key, name in ENV}
        image, key = (env.get(name) or None for _, name in OPTIONAL_ENV)
        return cls(
            **{**values, "volume": Path(values["volume"]), "memory_root": Path(values["memory_root"])},
            build_host_image=image,
            build_host_run_key=Path(key) if key else None,
        )


def workspace_for(
    repo: Mapping[str, Any], config: LocalConfig, *, docker: Docker, remote: Remote, read_only: bool
) -> DockerWorkspace:
    """D-62, D-86: a node whose repository's stacks build only on macOS runs on a build host; any other in the run
    container, with its repository's toolchain (D-71). No build host configured refuses such a node."""
    if not needs_macos(repo):
        return DockerWorkspace(
            docker,
            volume=config.volume,
            remote=remote,
            image=config.image,
            proxy=config.proxy,
            read_only=read_only,
            toolchain=toolchain_of(repo),
        )
    if config.build_host_image is None or config.build_host_run_key is None:
        names = " and ".join(name for _, name in OPTIONAL_ENV)
        raise RefusedError(f"this node's repository builds on macOS: a build host needs {names} set (D-62)")
    return BuildHostWorkspace(
        docker,
        volume=config.volume,
        remote=remote,
        image=config.build_host_image,
        proxy=config.proxy,
        read_only=read_only,
        run_key=config.build_host_run_key,
    )


class StaticKey:
    """The one test gateway key, for every run; revoking it does nothing (M07 mints a key per run)."""

    def __init__(self, key: str) -> None:
        self._key = key

    def __repr__(self) -> str:
        return "StaticKey(***)"

    def mint(self, ask: object) -> str:
        return self._key

    def revoke(self, key: str) -> None:
        return None


def local_origin(root: Path | str) -> Path:
    """The local bare repository every fetch and push URL of `origin` names, as git resolves them."""
    root = Path(root)
    urls = [*_urls(root, "--all"), *_urls(root, "--push", "--all")]
    paths = {_bare(root, url) for url in urls}
    if len(paths) != 1:
        raise RefusedError(f"origin names more than one repository: {_LOCAL}")
    return paths.pop()


def _urls(root: Path, *flags: str) -> list[str]:
    done = subprocess.run(  # noqa: S603 - fixed arguments
        ["git", "remote", "get-url", *flags, "origin"],  # noqa: S607 - the person's git, as the state writes use
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise RefusedError(f"the repository has no remote origin: {_LOCAL}")
    return done.stdout.split()


def _bare(root: Path, url: str) -> Path:
    if "://" in url:
        parsed = urlparse(url)
        if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
            raise RefusedError(f"origin is {parsed.scheme}://{parsed.hostname or ''}: {_LOCAL}")  # never its userinfo
        url = unquote(parsed.path)
    elif ":" in url and "/" not in url.split(":", 1)[0]:
        raise RefusedError(f"origin is {url.split(':', 1)[0]}: (an ssh remote): {_LOCAL}")
    path = (root / url).resolve()
    done = subprocess.run(  # noqa: S603 - the path is one argument, never a shell
        ["git", "--git-dir", str(path), "rev-parse", "--is-bare-repository"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0 or done.stdout.strip() != "true":
        raise RefusedError(f"origin {path} is no local bare repository: {_LOCAL}")
    return path


def run_local(
    root: Path | str,
    node_id: str,
    *,
    harness: Path,
    config: LocalConfig,
    catalogue: Catalogue,
    change: str | None = None,
    prompt: str | None = None,
    docker: Docker | None = None,
    models: Callable[[str, int], Any] | None = None,
    bundle: Bundle | None = None,
) -> Ran:
    """Runs `node_id`, or resumes it if it is paused. `docker`, `models` and `bundle` stand in for the daemon, the
    gateway's models and the harness checkout's bundle (a test's)."""
    root = Path(root)
    origin = local_origin(root)
    profile = checkout_profile(root)
    if profile is None:
        raise UsageError(".harness/config.yaml not found; run sdlc init")
    a = active_plan(root, change)
    base = str(a.plan["baseBranch"])
    committed = profile_of(commit_reader(origin, f"refs/heads/{base}")(".harness/config.yaml"))
    if committed is None:
        raise RefusedError(f".harness/config.yaml is not on {base} in origin: land the onboarding there (sdlc init)")
    for seen in (profile, committed):  # the worktree cannot lower the profile its base branch commits
        if catalogue.is_regulated(seen):
            raise RefusedError(f"local mode refuses the regulated profile, and a profile it cannot read ({seen})")
    # anchored outside the change (carried D-35): plan.json's base must be the recorded one, so the profile checked
    # above is the base's, and the checkout's must equal it
    gov = governance(root, a.change_id, a.plan, catalogue=catalogue)
    found = load_platform(checkout_reader(root), catalogue, profile=gov.profile)
    if found.problems:  # fails closed: a platform the schema refuses is never run on
        raise RefusedError("; ".join(p.text for p in found.problems))
    node = by_id(a.plan, node_id)
    declared = {str(r.get("name")): r for r in (found.platform or {}).get("repos") or [] if isinstance(r, Mapping)}
    name = str(node.get("repo") or (found.platform or {}).get("id") or "")
    if name not in declared:
        raise RefusedError(f"{node_id}'s repository {name or '(none)'} is not one {PLATFORM} declares")
    agent = _agent(harness / "definitions" / "agents", str(node.get("agent") or ""))
    workspace = workspace_for(  # before the claim: a node no host can run writes nothing
        declared[name],
        config,
        docker=docker or DockerCli(),
        remote=Remote.local(origin),
        read_only=bool(agent.definition.get("readOnly")),
    )
    paused = node["status"] in PAUSED
    model = None
    if paused:
        held = (node.get("claim") or {}).get("runId") or ""
        model = resumable_record(a, node_id, held, statuses=(node["status"],)).get("model")
    registers = harness / "governance"
    bundle = bundle or compile_bundle(harness)
    setup = compose(
        root,
        node_id,
        definitions=Definitions(
            agent,
            load_skills(harness / "definitions" / "skills"),
            head(harness),
            contract=load_contract(harness / "definitions" / "agents"),
        ),
        gateway=Gateway(
            config.gateway_url,
            Model.model_validate(read_data(registers / "models.yaml")),
            json.loads((registers / "router-rules.json").read_text(encoding="utf-8")),
        ),
        bundle=bundle,
        identity=Identity(squad=gov.squad, profile=gov.profile, requester=gov.requester, platform=gov.platform),
        volume=config.volume,
        memory_root=config.memory_root,
        repository=memory_key(name, origin),
        squad_session_id=squad_session(root, gov.squad),  # the checkout's, as a person's hooks named it (D-27)
        readers=checkout_readers(root, change),
        prompt=prompt or default_prompt(node),
        change=change,
        model=model,
        models=models,
    )
    ports = Ports(StaticKey(config.gateway_key), workspace)
    go = resume_node if paused else run_node
    return go(root, node_id, catalogue=catalogue, bundle=bundle, ports=ports, setup=setup, change=change)


def memory_key(name: str, origin: Path) -> str:
    """`local/<name>-<hash>`: the memory store keys a repository by GitHub's `owner/name`, and a local one has no
    owner; `init` names every local `origin.git` `origin`, so the verified origin's path is in the key too."""
    return f"local/{name}-{hashlib.sha256(str(origin).encode()).hexdigest()[:12]}"


def _agent(directory: Path, name: str) -> LoadedAgent:
    """The definition the plan's bare agent name names: exactly one (the compiler holds bare names unique)."""
    found = [agent for agent in load_agents(directory) if agent.id == name]
    if len(found) != 1:
        raise RefusedError(f"the definitions have no agent {name or '(none)'}, or more than one")
    return found[0]


def head(harness: Path) -> str:
    """The commit the harness checkout's definitions are read at."""
    done = subprocess.run(
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=harness,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


PATH_MAX = 4096
_PATH_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._/-")


def safe_path(path: object) -> bool:
    """A path the prompt may name (run.test.ts:457; stricter than sdlc-harness `SAFE_PATH`, which also takes `a//b`
    and `./a`): relative, only `[A-Za-z0-9._/-]`, at most `PATH_MAX` characters, no empty, `.` or `..` part but one
    trailing `/`, which names a folder (`contracts/`). One pass, no backtracking."""
    if not isinstance(path, str) or not path or len(path) > PATH_MAX or not _PATH_CHARS.issuperset(path):
        return False
    return all(part not in ("", ".", "..") for part in path.removesuffix("/").split("/"))


def default_prompt(node: Mapping[str, Any]) -> str:
    """What a node's run is asked when the person gives no prompt: the node, its description, and the inputs and
    outputs it names by a safe path (standing rule a: a path, never text; anything else is left out)."""
    lines = [f"Run plan node {node['id']}.", str(node.get("description") or "")]
    for label, key in (("Inputs", "inputs"), ("Outputs", "outputs")):
        named = [path for path in node.get(key) or () if safe_path(path)]
        if named:
            lines.append(f"{label}: " + ", ".join(named))
    return "\n".join(line for line in lines if line)
