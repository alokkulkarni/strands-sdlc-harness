"""`sdlc init` (REQ-APR-005, REQ-STA-003; D-49, D-50): onboards a product repository in single-team mode.

Ported in part from sdlc-harness `21adf8c` `packages/cli/src/init.ts` (`newConfig`, `defaultSquad`, the platform file,
`ensureGitignore`, `ensureIntegrationBranch`, `withoutCredentials`, `slugName`) and `root-files.ts` (`INIT_GITIGNORE`).
It writes `.harness/config.yaml`, `.harness/platform.yaml` and `.harness/squads/default.yaml` as upstream's init wrote
them for a greenfield repository without stacks (each written once, never over a file that differs), adds the
harness's scratch to `.gitignore`, cuts the integration branch from main and makes the state branch.

The enforcement mode is D-49's, which replaces upstream's `github detect`: on a GitHub origin, branch protection on the
integration branch (or the default branch while GitHub has no integration branch) alone decides. Protected is
`github`; unprotected and private is `harness-fallback` where the profile allows it (lite, smart) and refused where it
does not (regulated); unprotected and public is refused in every profile. Protection that cannot be read counts as
none (CLAUDE.md rule 21). It is read before anything is written, so a refused init writes nothing, and recorded as the
config's `github` block; a config that has one keeps it. GitHub is reached through `RepoReads`, which the `sdlc`
command implements on the person's own `gh` login (D-50).

Not carried here (questions for the owner, PR 8a): the files upstream's init wrote for its Claude Code and Copilot
plugins (agent rules, settings, workflows, hooks, the devcontainer, the branch protection file, MCP files), the
plugins derived from `--mode`, `--template`, `--stacks` and `--plugins`, `--models-access`, `--security-block-on`,
`--create-repo`, and the onboarding commit, push and PR: the person commits the written files through a reviewed PR.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

from ruamel.yaml import YAML
from sdlc_core.schemas import validate_schema

from sdlc_state.catalogue import Catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import git, has_remote, ref_exists
from sdlc_state.github import origin_repo
from sdlc_state.plan_create import load_config
from sdlc_state.refs import assert_branch_name
from sdlc_state.repo_files import no_link
from sdlc_state.state import ensure_state_branch, fetch_branch, on_origin

CONFIG = ".harness/config.yaml"
PLATFORM = ".harness/platform.yaml"
SQUAD = ".harness/squads/default.yaml"
GITIGNORE = ".gitignore"

APPROVER_KEYS = ("specFreeze", "smeRules", "smePlan", "prApproval", "prodRelease", "crossSquad")

# The lines init writes to `.gitignore` (carried SDD 02 §2): the harness's scratch (`.harness/audit/` is the local
# buffer of the audit log, carried SDD 10 §3), a person's own Claude Code settings and operating systems' stray files.
INIT_GITIGNORE: tuple[str, ...] = (
    ".harness/tmp/",
    ".harness/cache/",
    ".harness/worktrees/",
    ".harness/audit/",
    ".harness/reports/",
    ".harness/repos/",
    ".claude/worktrees/",
    ".claude/settings.local.json",
    ".DS_Store",
    "Thumbs.db",
    "desktop.ini",
)

# What upstream's init enabled for a greenfield repository without stacks (`derivePlugins`), sdlc-governance in the
# regulated profile; the config's `marketplace` and `executors` as it wrote them (the carried schema needs them).
_PLUGINS = ("sdlc-core", "sdlc-design", "sdlc-docs", "sdlc-modernise", "sdlc-quality", "sdlc-release", "sdlc-reverse")
_MARKETPLACE = {"repo": "alokkulkarni/sdlc-harness", "channel": "stable"}
_EXECUTORS = ["claude-code", "claude-code-headless", "copilot-ide", "copilot-cli", "copilot-cloud"]
_SEVERITIES = ("critical", "high", "medium", "low")
# Squad `default`'s roster for those plugins (upstream's `rosterOf` over `ROLES`, carried SDD 12 §8).
_ROSTER: dict[str, dict[str, Any]] = {
    "lead": {"agents": ["orchestrator"], "instances": 1},
    "analyst": {"agents": ["requirements-analyst", "spec-author"], "instances": 1},
    "designer": {"agents": ["ux-designer", "drawio-architect"], "instances": 1},
    "tester": {"agents": ["backend-qa", "web-qa", "mobile-qa"], "instances": 2},
    "documenter": {"agents": ["okf-documenter"], "instances": 1},
    "reviewer": {"agents": ["critic", "validator", "security-reviewer"], "instances": 2},
    "brownfield": {
        "agents": [
            "characterisation-tester",
            "dependency-analyst",
            "migration-planner",
            "repo-cartographer",
            "rules-extractor",
            "ui-reverse-engineer",
            "upgrade-engineer",
        ],
        "instances": 1,
    },
}
# A GitHub login or team, or a Jira account: what the carried files name people by.
_BRANCH = re.compile(r"[A-Za-z0-9._/][A-Za-z0-9._/-]*")  # upstream github.ts: a name safe in the API's path
_PERSON = re.compile(r"@[A-Za-z0-9][A-Za-z0-9-]{0,38}(/[A-Za-z0-9][A-Za-z0-9._-]*)?|jira:[A-Za-z0-9:_.@-]+")


@dataclass(frozen=True)
class Repository:
    """The repository as GitHub describes it."""

    owner: str
    owner_type: Literal["user", "organization"]
    private: bool
    default_branch: str  # "" when GitHub names none


class RepoReads(Protocol):
    """What `sdlc init` reads of the repository's GitHub remote with the person's own `gh` login (D-49, D-50)."""

    def repository(self, root: Path) -> Repository:
        """Its owner and visibility; raises when GitHub cannot be read."""
        ...

    def protected(self, root: Path, branch: str) -> bool | None:
        """Whether `branch` has branch protection: True, False (not protected, or protection is not available on the
        repository's plan), None when GitHub has no such branch. Raises when it cannot be read."""
        ...

    def prod_reviewers(self, root: Path) -> bool:
        """Whether the `prod` environment has required reviewers (False when there is none); raises when it cannot be
        read."""
        ...


@dataclass(frozen=True)
class InitOptions:
    profile: str | None = None
    # --approver: every gate's approvers; --approvers: per gate, over --approver
    approver: Sequence[str] = ()
    approvers: Mapping[str, Sequence[str]] | None = None
    integration_branch: str | None = None


@dataclass(frozen=True)
class BranchState:
    name: str
    created: bool


@dataclass(frozen=True)
class InitResult:
    written: list[str]
    unchanged: list[str]
    kept: list[str]
    warnings: list[str]
    integration_branch: BranchState
    state_branch: BranchState
    enforcement: str
    # why the mode is what it is, in one line
    enforcement_why: str
    # the config's `github` block (None while origin is not on GitHub)
    github: dict[str, Any] | None = field(default=None)


def parse_approvers(value: str) -> dict[str, list[str]]:
    """`specFreeze=@a+@b,prodRelease=@c` → {specFreeze: [@a, @b], prodRelease: [@c]} (upstream's `approverMap`)."""
    out: dict[str, list[str]] = {}
    for pair in (p.strip() for p in value.split(",")):
        if not pair:
            continue
        key, _, people = pair.partition("=")
        if not key or not people:
            raise UsageError(f"--approvers expects key=@user pairs, got {pair}")
        if key not in APPROVER_KEYS:
            raise UsageError(f"unknown approver key: {key} (one of {', '.join(APPROVER_KEYS)})")
        out[key] = [p for p in people.split("+") if p]
    return out


def without_credentials(url: str) -> str:
    """A remote URL without credentials: `https://user:token@host/x` → `https://host/x` (carried rule 16)."""
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc or "@" not in parts.netloc:
        return url  # scp-style (git@host:owner/repo) or a path: no password to strip
    return urlunsplit(parts._replace(netloc=parts.netloc.rsplit("@", 1)[1]))


def slug_name(raw: str) -> str:
    """A squad-file name, `^[a-z][a-z0-9-]+$` (platform and squad schemas)."""
    s = re.sub(r"[^a-z0-9-]+", "-", re.sub(r"\.git$", "", raw.lower())).strip("-")
    return s if re.fullmatch(r"[a-z][a-z0-9-]+", s) else f"repo-{s or 'local'}"


def _dump(data: Any) -> str:
    y = YAML()
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 4096
    buf = io.StringIO()
    y.dump(data, buf)
    return buf.getvalue()


def _yaml(header: str, data: Any) -> str:
    return f"# {header}\n{_dump(data)}"


def _checked(what: str, schema: str, data: Any) -> None:
    check = validate_schema(schema, data)
    if not check.ok:
        raise UsageError(f"invalid {what}: {'; '.join(i.message for i in check.issues)}; fix the options named")


def _uniq(xs: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(xs))


def _profiles(catalogue: Catalogue) -> list[str]:
    return sorted(catalogue.required_gates)


def _new_config(o: InitOptions, catalogue: Catalogue, integration: str) -> dict[str, Any]:
    profile = o.profile or "lite"
    if profile not in catalogue.required_gates:
        raise UsageError(f"unknown profile: {profile} (one of {', '.join(_profiles(catalogue))})")
    if integration == "main":
        raise UsageError(
            "the integration branch cannot be main (carried D-26): pass --integration-branch develop, or leave it out"
        )
    approvers: dict[str, list[str]] = {}
    for key in APPROVER_KEYS:
        people = list((o.approvers or {}).get(key) or o.approver)
        for p in people:
            if not _PERSON.fullmatch(p):
                raise UsageError(
                    f"invalid approver {json.dumps(p)}: name a GitHub login (@user), a team (@org/team) or a jira: "
                    "account"
                )
        if people:
            approvers[key] = people
    if "specFreeze" not in approvers or "prodRelease" not in approvers:
        others = ", ".join(k for k in APPROVER_KEYS if k not in ("specFreeze", "prodRelease"))
        raise UsageError(
            "init needs who approves the spec freeze and the production release: pass --approver @<github-login> "
            f"(every gate), or --approvers specFreeze=@<login>,prodRelease=@<login> (also {others})"
        )
    floor = catalogue.security_block_on.get(profile, _SEVERITIES[:3])
    plugins = [*_PLUGINS]
    if catalogue.is_regulated(profile):
        plugins.insert(3, "sdlc-governance")
    config: dict[str, Any] = {
        "version": 1,
        "profile": profile,
        "marketplace": dict(_MARKETPLACE),
        "platform": {"repo": "local"},
        "plugins": plugins,
        "stacks": [],
        "executors": list(_EXECUTORS),
        "git": {
            "integrationBranch": integration,
            "releaseBranchPrefix": "release/",
            "protectedBranches": ["main", integration, "release/*"],
            "stateBranch": "harness-state",
        },
        "plan": {"leaseMinutes": 60},
        "security": {"blockOn": [s for s in _SEVERITIES if s in floor]},
        "approvers": approvers,
    }
    _checked("config", "harness-config", config)
    return config


def _squad(config: Mapping[str, Any], repo: str) -> dict[str, Any]:
    """Squad `default` (carried SDD 12 §2, §8): the roster, and gate owners from the approvers."""
    a = config.get("approvers") or {}
    owners: dict[str, list[str]] = {
        "productOwners": list(a.get("specFreeze") or []),
        "techLeads": _uniq([*(a.get("specFreeze") or []), *(a.get("prApproval") or []), *(a.get("crossSquad") or [])]),
    }
    smes = _uniq([*(a.get("smeRules") or []), *(a.get("smePlan") or [])])
    if smes:
        owners["smes"] = smes
    return {
        "id": "default",
        "platform": repo,
        "name": "Default squad",
        "roster": json.loads(json.dumps(_ROSTER)),
        "gateOwners": owners,
        "owns": [{"repo": repo, "paths": ["**"]}],
        "wipLimit": 2,
    }


def _platform(config: Mapping[str, Any], repo: str, url: str) -> dict[str, Any]:
    return {
        "version": 1,
        "id": repo,
        "name": f"{repo} (single-team)",
        "profile": config["profile"],
        "repos": [{"name": repo, "url": url or "local", "stacks": list(config.get("stacks") or []) or ["other"]}],
        "squads": ["squads/default.yaml"],
        "sharedTeams": {
            "release": {
                "agents": ["release-manager"],
                "instances": 1,
                "approvers": list((config.get("approvers") or {}).get("prodRelease") or []),
            }
        },
        "stateBranch": (config.get("git") or {}).get("stateBranch") or "harness-state",
    }


@dataclass(frozen=True)
class _Mode:
    enforcement: str
    why: str
    github: dict[str, Any] | None
    warnings: list[str]


_UNREAD = "or none this login can read (reading it needs admin rights)"  # GitHub answers 403 to a non-admin


def _protected(reads: RepoReads, root: Path, branch: str) -> bool | None:
    try:
        return reads.protected(root, branch)
    except Exception:  # protection that cannot be read counts as none (D-49, CLAUDE.md rule 21)
        return False


def enforcement_mode(root: Path, profile: str, integration: str, reads: RepoReads, catalogue: Catalogue) -> _Mode:
    """D-49: the mode branch protection alone decides, or a RefusedError where the profile or visibility refuses it."""
    allows_fallback = "harness-fallback" in catalogue.allowed_enforcement.get(profile, ())
    slug = origin_repo(root)
    if slug is None:
        where = "no origin" if not has_remote(root) else "origin is not a GitHub repository"
        if not allows_fallback:
            raise RefusedError(
                f"{where}: the {profile} profile needs a GitHub repository with branch protection (D-49); add a "
                "GitHub origin, protect its integration branch, then run sdlc init"
            )
        return _Mode("harness-fallback", f"{where}: the gates are the harness's own until it is on GitHub", None, [])
    try:
        repo = reads.repository(root)
    except Exception as err:
        raise RefusedError(
            f"GitHub could not be read for {slug} ({str(err).strip()}): sdlc init reads the mode from its branch "
            "protection (D-49); run gh auth login, then sdlc init again"
        ) from None
    protected = _protected(reads, root, integration)
    on = integration
    # the default branch goes into the request's path only when it is a branch name (upstream github.ts)
    if protected is None and _BRANCH.fullmatch(repo.default_branch) and repo.default_branch != integration:
        on = repo.default_branch
        protected = _protected(reads, root, on)
    warnings: list[str] = []
    if protected:
        enforcement, why = "github", f"{on} is protected"
        try:
            reviewers = reads.prod_reviewers(root)
            unread = ""
        except Exception as err:
            reviewers, unread = False, f" (its settings could not be read: {str(err).strip()})"
        if not reviewers:
            warnings.append(
                f"the prod environment has no required reviewers{unread}: the production approval is read as "
                "harness-fallback reads it (D-49): the prod job's first step runs sdlc gate verify --gate "
                "prod-release-approval, which needs a listed release approver's approving review on the release PR"
            )
    elif not repo.private:
        raise RefusedError(
            f"{slug} is public and {on} has no branch protection, {_UNREAD}: a public repository is onboarded only "
            f"with branch protection (D-49); protect {integration}, then run sdlc init again as a repository admin"
        )
    elif not allows_fallback:
        raise RefusedError(
            f"{slug} has no branch protection on {on}, {_UNREAD}, and the {profile} profile refuses "
            f"harness-fallback (D-49): protect {integration}, then run sdlc init again as a repository admin"
        )
    else:
        enforcement, why = "harness-fallback", f"{slug} is private and {on} has no branch protection, {_UNREAD}"
    block = {"owner": repo.owner, "ownerType": repo.owner_type, "enforcement": enforcement}
    return _Mode(enforcement, why, block, warnings)


def _origin_url(root: Path) -> str:
    """origin's URL as configured (before insteadOf rewrites), without credentials; "" without origin."""
    return without_credentials(git(root, ["config", "--get", "remote.origin.url"])) if has_remote(root) else ""


def _integration_source(root: Path, name: str) -> str | None:
    """Where the integration branch comes from: None when it exists here, else origin's or main (upstream's
    `ensureIntegrationBranch`); a UsageError when there is nothing to cut it from."""
    if ref_exists(root, f"refs/heads/{name}"):
        return None
    remote = has_remote(root)
    if remote and on_origin(root, name):
        return f"origin/{name}"
    if remote and on_origin(root, "main"):
        return "origin/main"
    if ref_exists(root, "refs/heads/main"):
        return "main"
    raise UsageError(f"cannot create {name}: no main branch; git switch -c main and commit first")


def _cut_integration(root: Path, name: str, source: str | None) -> bool:
    if source is None:
        return False
    if source == f"origin/{name}":
        fetch_branch(root, name)
        git(root, ["branch", "-q", "--track", name, f"refs/remotes/origin/{name}"])
        return False
    start = "refs/heads/main"
    if source == "origin/main":
        fetch_branch(root, "main")
        start = "refs/remotes/origin/main"
    # never tracking main (carried D-26): the person pushes it with the onboarding, tracking origin/<name>
    git(root, ["branch", "-q", "--no-track", name, start])
    return True


def _write_once(root: Path, path: str, text: str, written: list[str], unchanged: list[str], kept: list[str]) -> None:
    file = root / path
    if file.exists():
        (unchanged if file.read_text(encoding="utf-8", errors="replace") == text else kept).append(path)
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    written.append(path)


def _gitignore(root: Path) -> str | None:
    """`.gitignore` with init's missing lines added; None when it has them all."""
    file = root / GITIGNORE
    current = file.read_text(encoding="utf-8", errors="replace") if file.exists() else ""
    have = set(current.splitlines())
    missing = [e for e in INIT_GITIGNORE if e not in have]
    if not missing:
        return None
    sep = "" if current == "" or current.endswith("\n") else "\n"
    return f"{current}{sep}# sdlc scratch (SDD §8)\n" + "".join(f"{e}\n" for e in missing)


def _with_github(root: Path, block: Mapping[str, Any]) -> str:
    """The config's text with its `github` block set, its comments and the rest kept."""
    y = YAML()
    y.indent(mapping=2, sequence=4, offset=2)
    y.width = 4096
    doc = y.load((root / CONFIG).read_text(encoding="utf-8"))
    doc["github"] = dict(block)
    buf = io.StringIO()
    y.dump(doc, buf)
    return buf.getvalue()


def init(root: Path | str, o: InitOptions, *, catalogue: Catalogue, github: RepoReads) -> InitResult:
    """`sdlc init`: onboards the checkout at `root`; idempotent. Every check, D-49's refusals included, comes before
    the first write; a git failure cutting the branches afterwards leaves the files written (as upstream)."""
    root = Path(root)
    if o.integration_branch is not None:
        assert_branch_name(root, o.integration_branch, "--integration-branch")
    warnings: list[str] = []
    new_config: str | None = None
    if (root / CONFIG).exists():
        config = load_config(root)
        given = [
            flag
            for flag, value in (
                ("--profile", o.profile),
                ("--integration-branch", o.integration_branch),
                ("--approver", list(o.approver)),
                ("--approvers", o.approvers),
            )
            if value
        ]
        if given:
            warnings.append(f"config exists ({CONFIG}) and is the source; ignored {', '.join(given)}")
    else:
        config = _new_config(o, catalogue, o.integration_branch or "develop")
        new_config = _yaml("Written by sdlc init (D-49); this file is the source of the profile.", config)
    git_config = config.get("git") or {}
    integration = assert_branch_name(root, git_config.get("integrationBranch") or "develop", "git.integrationBranch")
    state_name = assert_branch_name(root, git_config.get("stateBranch") or "harness-state", "git.stateBranch")
    profile = str(config["profile"])

    block = config.get("github")
    if isinstance(block, Mapping):
        recorded = block.get("enforcement")
        if recorded not in catalogue.allowed_enforcement.get(profile, ()):  # D-49: whoever recorded it
            raise RefusedError(
                f"{CONFIG} records enforcement {recorded!r}, which the {profile} profile does not allow (D-49): "
                f"protect {integration}, set github.enforcement through a reviewed PR, then run sdlc init again"
            )
        mode = _Mode(str(recorded), f"as {CONFIG} records it", dict(block), [])
        config_text = None
    else:
        mode = enforcement_mode(root, profile, integration, github, catalogue)
        config_text = None
        if mode.github is not None:
            if new_config is None:
                config_text = _with_github(root, mode.github)
                _checked("config", "harness-config", {**config, "github": mode.github})
            else:
                config = {**config, "github": mode.github}
                _checked("config", "harness-config", config)
                new_config = _yaml("Written by sdlc init (D-49); this file is the source of the profile.", config)
    warnings += mode.warnings

    repo = slug_name(Path(_origin_url(root) or str(root)).name)
    platform = _platform(config, repo, _origin_url(root))
    squad = _squad(config, repo)
    _checked("platform", "platform", platform)
    _checked("squad", "squad", squad)
    source = _integration_source(root, integration)
    for path in (CONFIG, PLATFORM, SQUAD, GITIGNORE):
        no_link(root, path, "sdlc init")  # every check before the first write: a refused init writes nothing

    written: list[str] = []
    unchanged: list[str] = []
    kept: list[str] = []
    header = "Written by sdlc init (single-team mode, carried SDD 12 §8); after init this file is the source."
    if new_config is not None:
        _write_once(root, CONFIG, new_config, written, unchanged, kept)
    elif config_text is not None:
        (root / CONFIG).write_text(config_text, encoding="utf-8")
        written.append(f"{CONFIG} (github block)")
    else:
        unchanged.append(CONFIG)
    _write_once(root, PLATFORM, _yaml(header, platform), written, unchanged, kept)
    _write_once(root, SQUAD, _yaml(header, squad), written, unchanged, kept)
    ignore = _gitignore(root)
    if ignore is None:
        unchanged.append(GITIGNORE)
    else:
        (root / GITIGNORE).write_text(ignore, encoding="utf-8")
        written.append(GITIGNORE)

    created = _cut_integration(root, integration, source)
    state = ensure_state_branch(root, state_name)
    return InitResult(
        written,
        unchanged,
        kept,
        warnings,
        BranchState(integration, created),
        BranchState(state_name, state.created),
        mode.enforcement,
        mode.why,
        mode.github,
    )
