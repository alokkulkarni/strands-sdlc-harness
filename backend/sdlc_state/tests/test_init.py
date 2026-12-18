"""`sdlc init` (REQ-APR-005, REQ-STA-003; D-49, D-50): the single team's `.harness/` files, the scratch lines of
`.gitignore`, the integration and state branches, and the enforcement mode read from branch protection alone.

Ported from sdlc-harness `21adf8c` `packages/cli/test/edges.test.ts` 24, 89, 98, `review.test.ts` 97 (its
--integration-branch half), 133, 159, 179, `plan-create.test.ts` 143 and `audit.test.ts` 79, on the library; the
command's halves (exit codes, `--json`) are `backend/sdlc_cli/tests/test_cli_init.py`. The files are those upstream's
init wrote (`init_files`, the probe every library test onboards with). D-49's modes have no upstream case (upstream's
`github detect` also asked for environment reviewers): the cases below are new.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from init_files import CONFIG, PLATFORM, SQUAD, owners_yaml
from repo_fake import FakeRepo
from ruamel.yaml import YAML
from scratch import IDENTITY, configure, git, put, read
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.init import (
    INIT_GITIGNORE,
    InitOptions,
    InitResult,
    init,
    parse_approvers,
    slug_name,
    without_credentials,
)

CATALOGUE = load_catalogue(Path(__file__).resolve().parents[3] / "definitions")
EVERY = ["@po"]
# init_files' approvers: one person or two per gate
APPROVERS = {
    "specFreeze": ["@po"],
    "smeRules": ["@sme"],
    "smePlan": ["@sme"],
    "prApproval": ["@tl"],
    "prodRelease": ["@rel"],
    "crossSquad": ["@tl"],
}
FILES = [".harness/config.yaml", ".harness/platform.yaml", ".harness/squads/default.yaml", ".gitignore"]


def yaml(text: str) -> Any:
    return YAML(typ="safe").load(text)


def scratch(base: Path, *, remote: bool = False, name: str = "repo") -> tuple[Path, Path | None]:
    """A repository with one commit on main (upstream's `scratchRepo`); with `remote`, a bare origin it is pushed to."""
    repo = base / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    configure(repo, "Test", "test@example.invalid")
    put(repo, "README.md", "# product\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: initial")
    origin = None
    if remote:
        origin = base / "origin.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(origin))
        git(repo, "remote", "add", "origin", str(origin))
        git(repo, "push", "-q", "-u", "origin", "main")
    return repo, origin


def github_origin(repo: Path, url: str) -> Path:
    """origin at a GitHub `url`, served from a local bare repository through `insteadOf` (upstream's `githubOrigin`)."""
    bare = repo.parent / "github-origin.git"
    git(repo.parent, "init", "-q", "--bare", "-b", "main", str(bare))
    git(repo, "remote", "add", "origin", url)
    git(repo, "config", f"url.{bare}.insteadOf", url)
    git(repo, "push", "-q", "origin", "main")
    return bare


def run(repo: Path, github: FakeRepo | None = None, **o: Any) -> InitResult:
    if "approver" not in o and "approvers" not in o and not (repo / ".harness/config.yaml").exists():
        o["approvers"] = APPROVERS
    return init(repo, InitOptions(**o), catalogue=CATALOGUE, github=github or FakeRepo())


def land(repo: Path, integration: str = "develop") -> None:
    """Upstream's `landInit`: init's files committed on the integration branch, and pushed when there is a remote."""
    git(repo, "switch", "-q", integration)
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: onboard sdlc-harness")
    if git(repo, "remote"):
        git(repo, "push", "-q", "origin", integration)


def nothing_written(repo: Path) -> None:
    assert not (repo / ".harness").exists()
    assert not (repo / ".gitignore").exists()
    assert git(repo, "branch", "--list", "develop", "harness-state") == ""


# --- the files and branches ----------------------------------------------------------------------------------------


def test_a_first_run_writes_the_files_upstream_init_wrote_and_cuts_both_branches(tmp_path: Path) -> None:
    repo, origin = scratch(tmp_path, remote=True)
    r = run(repo)
    assert r.written == FILES
    assert (r.unchanged, r.kept) == ([], [])
    config = CONFIG.format(profile="lite", governance="", medium="")
    assert yaml(read(repo, ".harness/config.yaml")) == yaml(config)
    platform = yaml(PLATFORM.format(profile="lite"))
    platform["repos"][0]["url"] = str(origin)
    assert yaml(read(repo, ".harness/platform.yaml")) == platform
    squad = {"productOwners": ["@po"], "techLeads": ["@po", "@tl"], "smes": ["@sme"]}
    assert yaml(read(repo, ".harness/squads/default.yaml")) == yaml(SQUAD.format(owners=owners_yaml(squad)))
    assert (r.integration_branch.name, r.integration_branch.created) == ("develop", True)
    assert git(repo, "rev-parse", "develop") == git(repo, "rev-parse", "origin/main")
    assert (r.state_branch.name, r.state_branch.created) == ("harness-state", True)
    assert git(origin, "rev-parse", "harness-state") == git(repo, "rev-parse", "harness-state")  # type: ignore[arg-type]
    # origin is not on GitHub: no github block, and the mode the gates read is harness-fallback
    assert r.enforcement == "harness-fallback"
    assert r.github is None
    assert "github" not in yaml(read(repo, ".harness/config.yaml"))


def test_the_regulated_profile_adds_governance_and_blocks_on_medium(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    run(repo, FakeRepo(protection={"develop": True}), profile="regulated")
    config = CONFIG.format(profile="regulated", governance="  - sdlc-governance\n", medium="    - medium\n")
    want = yaml(config)
    want["github"] = {"owner": "acme", "ownerType": "organization", "enforcement": "github"}
    assert yaml(read(repo, ".harness/config.yaml")) == want


# audit.test.ts 79
def test_init_git_ignores_the_harness_scratch_and_the_local_audit_buffer(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    put(repo, ".gitignore", "node_modules/\n.harness/tmp/")
    run(repo, approver=EVERY)
    text = read(repo, ".gitignore")
    assert text.startswith("node_modules/\n.harness/tmp/\n")
    lines = text.splitlines()
    assert ".harness/audit/" in lines
    assert all(e in lines for e in INIT_GITIGNORE)
    assert lines.count(".harness/tmp/") == 1


def test_a_re_run_writes_nothing_and_keeps_a_file_that_differs(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    run(repo)
    put(repo, ".harness/platform.yaml", "# the team's own\n" + read(repo, ".harness/platform.yaml"))
    r = run(repo)
    assert r.written == []
    assert r.kept == [".harness/platform.yaml"]
    assert r.unchanged == [".harness/config.yaml", ".harness/squads/default.yaml", ".gitignore"]
    assert read(repo, ".harness/platform.yaml").startswith("# the team's own\n")
    assert (r.integration_branch.created, r.state_branch.created) == (False, False)


# edges.test.ts 24
def test_a_second_clone_of_an_onboarded_repository_tracks_develop_and_the_state_branch_and_writes_nothing(
    tmp_path: Path,
) -> None:
    repo, origin = scratch(tmp_path, remote=True)
    run(repo)
    land(repo)
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(origin), str(clone))
    configure(clone, "C", "c@example.invalid")
    git(clone, "switch", "-q", "develop")
    git(clone, "branch", "-q", "-D", "main")
    r = run(clone)
    assert r.written == []
    assert (r.integration_branch.created, r.state_branch.created) == (False, False)
    assert git(clone, "rev-parse", "harness-state") == git(origin, "rev-parse", "harness-state")  # type: ignore[arg-type]


# review.test.ts 159
def test_init_works_in_a_single_branch_clone(tmp_path: Path) -> None:
    repo, origin = scratch(tmp_path, remote=True)
    run(repo)
    land(repo)
    single = tmp_path / "single"
    git(tmp_path, "clone", "-q", "--single-branch", "-b", "develop", str(origin), str(single))
    configure(single, "S", "s@example.invalid")
    r = run(single)
    assert (r.state_branch.name, r.state_branch.created) == ("harness-state", False)
    assert r.written == []


def test_an_integration_branch_origin_has_is_taken_from_origin(tmp_path: Path) -> None:
    repo, origin = scratch(tmp_path, remote=True)
    git(repo, "switch", "-q", "-c", "develop")
    put(repo, "x.txt", "x\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "feat: develop's own")
    git(repo, "push", "-q", "origin", "develop")
    git(repo, "switch", "-q", "main")
    git(repo, "branch", "-q", "-D", "develop")
    r = run(repo)
    assert r.integration_branch.created is False
    assert git(repo, "rev-parse", "develop") == git(origin, "rev-parse", "develop")  # type: ignore[arg-type]


def test_without_a_main_branch_init_refuses_to_cut_the_integration_branch_and_writes_nothing(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    git(repo, "branch", "-q", "-m", "main", "trunk")
    with pytest.raises(UsageError, match="cannot create develop: no main branch"):
        run(repo)
    nothing_written(repo)


# review.test.ts 133
def test_strips_credentials_from_the_origin_url_before_writing_platform_yaml(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://someone:TOKEN-PLACEHOLDER@github.com/acme/web.git")
    run(repo, approver=["@o"])
    platform = yaml(read(repo, ".harness/platform.yaml"))
    assert platform["repos"][0]["url"] == "https://github.com/acme/web.git"
    assert platform["id"] == "web"
    assert "TOKEN-PLACEHOLDER" not in read(repo, ".harness/platform.yaml")


def test_without_credentials_and_slug_name() -> None:
    assert without_credentials("https://u:p@host/x.git") == "https://host/x.git"
    assert without_credentials("https://u@host/x.git") == "https://host/x.git"
    assert without_credentials("https://host/x.git") == "https://host/x.git"
    assert without_credentials("git@github.com:acme/web.git") == "git@github.com:acme/web.git"
    assert without_credentials("/srv/origin.git") == "/srv/origin.git"
    assert slug_name("Web.App.git") == "web-app"
    assert slug_name("x") == "repo-x"
    assert slug_name("") == "repo-local"


# --- the options -----------------------------------------------------------------------------------------------------


# edges.test.ts 89 (its first-run half)
def test_a_first_run_needs_who_approves_the_spec_freeze_and_the_production_release(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    with pytest.raises(UsageError, match="--approver @<github-login>"):
        run(repo, approvers={})
    with pytest.raises(UsageError, match="--approver"):
        run(repo, approvers={"specFreeze": ["@a"]})
    nothing_written(repo)


# edges.test.ts 98, review.test.ts 179 (unknown keys)
def test_approvers_take_several_people_per_gate_and_refuse_a_malformed_pair_or_an_unknown_key() -> None:
    assert parse_approvers("specFreeze=@a+@b,prodRelease=@c") == {"specFreeze": ["@a", "@b"], "prodRelease": ["@c"]}
    assert parse_approvers(" specFreeze=@a , prodRelease=@c ,") == {"specFreeze": ["@a"], "prodRelease": ["@c"]}
    for bad in ("specFreeze", "specFreeze=", "=@a"):
        with pytest.raises(UsageError, match=f"--approvers expects key=@user pairs, got {bad}"):
            parse_approvers(bad)
    with pytest.raises(UsageError, match="unknown approver key: specfreeze \\(one of specFreeze, smeRules"):
        parse_approvers("specfreeze=@a,prodRelease=@b")


def test_approver_names_every_gate_and_approvers_override_it_per_gate(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    run(repo, approver=["@o"], approvers={"prodRelease": ["@r1", "@r2"]})
    approvers = yaml(read(repo, ".harness/config.yaml"))["approvers"]
    assert approvers == {**{k: ["@o"] for k in APPROVERS}, "prodRelease": ["@r1", "@r2"]}
    assert yaml(read(repo, ".harness/platform.yaml"))["sharedTeams"]["release"]["approvers"] == ["@r1", "@r2"]
    owners = yaml(read(repo, ".harness/squads/default.yaml"))["gateOwners"]
    assert owners == {"productOwners": ["@o"], "techLeads": ["@o"], "smes": ["@o"]}


def test_an_approver_that_is_not_a_login_is_refused_by_the_schema(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    with pytest.raises(UsageError, match="invalid"):
        run(repo, approver=["not a login\nprofile: regulated"])
    nothing_written(repo)


# review.test.ts 97 (--integration-branch), plan-create.test.ts 143
def test_refuses_an_integration_branch_that_is_not_a_branch_name_or_is_main(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    with pytest.raises(UsageError, match=r'--integration-branch "bad\.\.name" is not a valid branch name'):
        run(repo, approver=["@o"], integration_branch="bad..name")
    with pytest.raises(UsageError, match="the integration branch cannot be main"):
        run(repo, approver=["@o"], integration_branch="main")
    nothing_written(repo)


def test_an_integration_branch_of_its_own_name(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    r = run(repo, approver=["@o"], integration_branch="trunk")
    assert r.integration_branch.name == "trunk"
    git_config = yaml(read(repo, ".harness/config.yaml"))["git"]
    assert git_config["integrationBranch"] == "trunk"
    assert git_config["protectedBranches"] == ["main", "trunk", "release/*"]


def test_an_unknown_profile_is_refused(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    with pytest.raises(UsageError, match="unknown profile: chaos \\(one of lite, regulated, smart\\)"):
        run(repo, profile="chaos")
    nothing_written(repo)


# edges.test.ts 89 (its existing-config half)
def test_an_invalid_existing_config_is_refused(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    put(repo, ".harness/config.yaml", "version: 1\nprofile: chaos\n")
    with pytest.raises(UsageError, match=r"config\.yaml is invalid"):
        run(repo, approver=["@o"])
    assert not (repo / ".harness/platform.yaml").exists()


# review.test.ts 179 (the warning)
def test_options_a_config_already_settles_are_ignored_with_a_warning(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    run(repo, approver=["@o"])
    r = run(repo, profile="regulated", integration_branch="trunk", approver=["@x"], approvers={"specFreeze": ["@y"]})
    assert r.warnings == [
        "config exists (.harness/config.yaml) and is the source; ignored --profile, --integration-branch, --approver, "
        "--approvers"
    ]
    assert yaml(read(repo, ".harness/config.yaml"))["profile"] == "lite"
    assert r.integration_branch.name == "develop"


# --- the enforcement mode (D-49) -------------------------------------------------------------------------------------


@pytest.mark.parametrize("profile", ["lite", "smart", "regulated"])
def test_a_protected_integration_branch_is_github_in_every_profile(tmp_path: Path, profile: str) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "git@github.com:acme/web.git")
    hub = FakeRepo(owner="dev", owner_type="user", protection={"develop": True})
    r = run(repo, hub, profile=profile)
    block = {"owner": "dev", "ownerType": "user", "enforcement": "github"}
    assert (r.enforcement, r.github) == ("github", block)
    assert yaml(read(repo, ".harness/config.yaml"))["github"] == block
    assert r.warnings == []
    assert ("protected", "develop") in hub.reads


def test_protection_is_read_on_the_default_branch_while_github_has_no_integration_branch(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    hub = FakeRepo(default_branch="trunk", protection={"trunk": True})
    r = run(repo, hub)
    assert r.enforcement == "github"
    assert [b for what, b in hub.reads if what == "protected"] == ["develop", "trunk"]
    # an unprotected integration branch is unprotected, whatever the default branch's
    hub = FakeRepo(protection={"develop": False, "main": True})
    repo2, _ = scratch(tmp_path / "two")
    github_origin(repo2, "https://github.com/acme/web.git")
    assert run(repo2, hub).enforcement == "harness-fallback"
    assert [b for what, b in hub.reads if what == "protected"] == ["develop"]


def test_a_default_branch_that_is_no_branch_name_is_not_asked_about(tmp_path: Path) -> None:
    # upstream github.ts:104: the default branch goes into the request's path only when it is a branch name (critic F-4)
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    hub = FakeRepo(default_branch="trunk%2F..#x", protection={"trunk%2F..#x": True})
    assert run(repo, hub).enforcement == "harness-fallback"
    assert [b for what, b in hub.reads if what == "protected"] == ["develop"]


def test_a_github_repository_without_prod_reviewers_is_told_how_its_production_approval_is_read(
    tmp_path: Path,
) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    r = run(repo, FakeRepo(protection={"develop": True}, prod_reviewers_set=False))
    assert r.enforcement == "github"
    [warning] = r.warnings
    assert "the prod environment has no required reviewers" in warning
    assert "prod-release-approval" in warning
    # an environment that cannot be read counts as one without reviewers (fail closed)
    repo2, _ = scratch(tmp_path / "two")
    github_origin(repo2, "https://github.com/acme/web.git")
    r2 = run(repo2, FakeRepo(protection={"develop": True}, unreadable_prod=True))
    [warning2] = r2.warnings
    assert "could not be read" in warning2


@pytest.mark.parametrize("profile", ["lite", "smart"])
def test_an_unprotected_private_repository_is_harness_fallback_in_lite_and_smart(tmp_path: Path, profile: str) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    r = run(repo, FakeRepo(private=True, protection={"develop": False}), profile=profile)
    assert r.enforcement == "harness-fallback"
    assert r.enforcement_why.endswith("or none this login can read (reading it needs admin rights)")
    assert yaml(read(repo, ".harness/config.yaml"))["github"]["enforcement"] == "harness-fallback"


def test_an_unprotected_private_repository_is_refused_in_regulated_and_nothing_is_written(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    with pytest.raises(RefusedError, match="the regulated profile refuses harness-fallback") as refused:
        run(repo, FakeRepo(private=True), profile="regulated")
    assert "or none this login can read (reading it needs admin rights)" in str(refused.value)  # critic R2-1
    nothing_written(repo)


@pytest.mark.parametrize("profile", ["lite", "smart", "regulated"])
def test_an_unprotected_public_repository_is_refused_in_every_profile(tmp_path: Path, profile: str) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    with pytest.raises(RefusedError, match="acme/web is public and develop has no branch protection") as refused:
        run(repo, FakeRepo(private=False, protection={"develop": False}), profile=profile)
    # GitHub answers 403 to a login without admin rights, read as none: the refusal says so (critic F-5, validator V-2)
    assert "or none this login can read (reading it needs admin rights)" in str(refused.value)
    nothing_written(repo)


def test_protection_that_cannot_be_read_counts_as_none(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    r = run(repo, FakeRepo(private=True, unreadable_protection={"develop"}))
    assert r.enforcement == "harness-fallback"
    repo2, _ = scratch(tmp_path / "two")
    github_origin(repo2, "https://github.com/acme/web.git")
    with pytest.raises(RefusedError, match="is public"):
        run(repo2, FakeRepo(private=False, unreadable_protection={"develop"}))


def test_a_repository_github_cannot_read_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    with pytest.raises(RefusedError, match=r"GitHub could not be read for acme/web .*HTTP 502"):
        run(repo, FakeRepo(unreadable_repo=True))
    nothing_written(repo)


def test_a_regulated_repository_whose_origin_is_not_on_github_is_refused(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path, remote=True)
    with pytest.raises(RefusedError, match="origin is not a GitHub repository"):
        run(repo, profile="regulated")
    nothing_written(repo)
    repo2, _ = scratch(tmp_path / "local")
    with pytest.raises(RefusedError, match="no origin"):
        run(repo2, profile="regulated")


def test_a_config_with_a_github_block_keeps_it_and_github_is_not_asked(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    run(repo, FakeRepo(protection={"develop": True}))
    hub = FakeRepo(unreadable_repo=True)
    r = run(repo, hub)
    assert hub.reads == []
    assert r.enforcement == "github"
    assert ".harness/config.yaml" in r.unchanged


def test_a_kept_github_block_whose_mode_the_profile_does_not_allow_is_refused_before_anything_is_written(
    tmp_path: Path,
) -> None:
    # D-49, SDD 10: the regulated profile refuses harness-fallback, whoever recorded it (critic and validator F-1)
    repo, _ = scratch(tmp_path)
    github_origin(repo, "https://github.com/acme/web.git")
    run(repo, profile="regulated", github=FakeRepo(protection={"develop": True}))
    for path in (".harness/platform.yaml", ".harness/squads/default.yaml"):
        (repo / path).unlink()
    for enforcement in ("harness-fallback", None):
        config = yaml(read(repo, ".harness/config.yaml"))
        config["github"]["enforcement"] = enforcement
        if enforcement is None:
            del config["github"]["enforcement"]
        put(repo, ".harness/config.yaml", "")
        YAML().dump(config, repo / ".harness/config.yaml")
        hub = FakeRepo(protection={"develop": True})
        # a block without a mode is no valid config: the schema refuses it before the profile is asked
        refused = (RefusedError, "the regulated profile does not allow") if enforcement else (UsageError, "is invalid")
        with pytest.raises(refused[0], match=refused[1]):
            run(repo, hub)
        assert hub.reads == []
        assert not (repo / ".harness/platform.yaml").exists()
        assert not (repo / ".harness/squads/default.yaml").exists()


def test_an_onboarded_config_without_a_github_block_gets_one_with_its_comments_kept(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    run(repo)  # no origin yet: no block
    put(repo, ".harness/config.yaml", "# the team's note\n" + read(repo, ".harness/config.yaml"))
    github_origin(repo, "https://github.com/acme/web.git")
    r = run(repo, FakeRepo(protection={"develop": False}))
    assert r.written == [".harness/config.yaml (github block)"]
    text = read(repo, ".harness/config.yaml")
    assert text.startswith("# the team's note\n")
    assert yaml(text)["github"] == {"owner": "acme", "ownerType": "organization", "enforcement": "harness-fallback"}
    # an onboarded regulated config is refused the same way, writing nothing
    repo2, _ = scratch(tmp_path / "two")
    github_origin(repo2, "https://github.com/acme/web.git")
    run(repo2, profile="regulated", github=FakeRepo(protection={"develop": True}))
    config = yaml(read(repo2, ".harness/config.yaml"))
    del config["github"]
    put(repo2, ".harness/config.yaml", "")
    YAML().dump(config, repo2 / ".harness/config.yaml")
    before = read(repo2, ".harness/config.yaml")
    with pytest.raises(RefusedError, match="regulated"):
        run(repo2, FakeRepo(protection={"develop": False}))
    assert read(repo2, ".harness/config.yaml") == before
