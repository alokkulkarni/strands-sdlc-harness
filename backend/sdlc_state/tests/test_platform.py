"""The platform and its squads, single-team mode (carried SDD 12 §8; sdlc-harness owner decision 59).

Ported from sdlc-harness `21adf8c` `packages/cli/test/platform.test.ts`, `platform-malformed.test.ts` and
`squad.test.ts`, with `mcp.test.ts`'s `repoFile` case. Upstream drives `harness platform validate` and
`harness squad validate` on a platform repository; those commands are not in D-51's list and platform mode comes with
squads in M13, so the cases call the loader on the single-team files (`.harness/platform.yaml`, `.harness/squads/`)
that `harness init` wrote. The cases on path ownership across squads (`covers`) are M13's. `plan/port-ledger-m04.md`
maps every case.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from init_files import CONFIG, FULL, PLATFORM, SQUAD, owners_yaml
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_create import load_squad
from sdlc_state.platform import (
    Got,
    PlatformSet,
    Reader,
    checkout_profile,
    checkout_reader,
    commit_reader,
    load_platform,
    repo_file,
    usable_squad,
)

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = load_catalogue(REPO / "definitions")
SQUAD_FILE = ".harness/squads/default.yaml"
GIT = shutil.which("git") or "git"
HOW_TO = re.compile(r"needs at least one GitHub login \(@login\) here.*add the person's GitHub login")


def files(
    *, profile: str | None = "lite", owners: dict[str, list[str]] | None = None, approvers: tuple[str, ...] = ("@rel",)
) -> dict[str, str]:
    """The single-team files init writes; `profile=None` leaves platform.yaml without one."""
    listed = "\n".join(f'      - "{a}"' for a in approvers)
    platform = PLATFORM.format(profile=profile or "lite").replace('      - "@rel"', listed)
    if profile is None:
        platform = platform.replace("profile: lite\n", "")
    return {
        ".harness/platform.yaml": platform,
        SQUAD_FILE: SQUAD.format(owners=owners_yaml(owners or FULL)),
    }


def reader(found: dict[str, str]) -> Reader:
    return lambda f: Got(text=found[f]) if f in found else Got(problem="does not exist")


def texts(found: PlatformSet) -> str:
    return "\n".join(p.text for p in found.problems)


def checkout(root: Path, found: dict[str, str], config: str | None = None) -> Path:
    for name, text in found.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    if config is not None:
        (root / ".harness/config.yaml").write_text(config)
    return root


# --- platform.test.ts: single team (SDD 12 §8) -----------------------------------------------------------------------


def test_the_files_init_writes_load_with_squad_default_and_no_problem() -> None:
    found = load_platform(reader(files()), CATALOGUE)
    assert (found.problems, [s.id for s in found.squads]) == ([], ["default"])
    assert found.platform is not None and found.platform["id"] == "origin"


def test_without_platform_mode_a_root_platform_yaml_is_not_read_the_single_teams_file_is(tmp_path: Path) -> None:
    # upstream's hint names HARNESS_PLATFORM_REPO=1: platform mode is M13's, so the hint is init's alone
    checkout(tmp_path, {"platform.yaml": files()[".harness/platform.yaml"]})
    found = load_platform(checkout_reader(tmp_path), CATALOGUE)
    assert texts(found) == ".harness/platform.yaml: is missing: run sdlc init"
    assert found.squads == []


# --- platform.test.ts: M16 test 1 (the cases that are not platform mode's) -------------------------------------------


def test_refuses_a_squad_the_platform_does_not_list_and_invalid_yaml() -> None:
    with pytest.raises(RefusedError, match=r"squad lending is not in \.harness/platform\.yaml on develop"):
        usable_squad(load_platform(reader(files()), CATALOGUE), "lending", "develop")
    bad = load_platform(reader({**files(), SQUAD_FILE: "id: [unclosed\n"}), CATALOGUE)
    assert re.search(r"squads/default\.yaml: is not valid YAML", texts(bad))
    worse = load_platform(reader({".harness/platform.yaml": "squads: [\n"}), CATALOGUE)
    assert re.search(r"platform\.yaml: is not valid YAML", texts(worse))


def test_refuses_a_squad_path_that_leaves_harness() -> None:
    found = files()
    found[".harness/platform.yaml"] = found[".harness/platform.yaml"].replace(
        "  - squads/default.yaml\n", "  - squads/default.yaml\n  - ../outside.yaml\n"
    )
    assert "squad path ../outside.yaml leaves .harness/" in texts(load_platform(reader(found), CATALOGUE))


# --- platform.test.ts: regulated, deciding roles need GitHub logins (owner decision 59) ------------------------------


def test_refuses_a_regulated_squad_whose_product_owners_or_tech_leads_are_only_jira_accounts_with_a_how_to() -> None:
    jira_po = load_platform(
        reader(files(profile="regulated", owners={**FULL, "productOwners": ["jira:acc-po"]})), CATALOGUE
    )
    assert re.search(r"squads/default\.yaml gateOwners\.productOwners: the regulated profile", texts(jira_po))
    assert HOW_TO.search(texts(jira_po))
    with pytest.raises(RefusedError, match=r"gateOwners\.productOwners: the regulated profile"):
        usable_squad(jira_po, "default", "develop")
    # a team is not resolved, so it is no GitHub login either
    team = load_platform(
        reader(files(profile="regulated", owners={**FULL, "techLeads": ["jira:cards-tl", "@org/leads"]})), CATALOGUE
    )
    assert re.search(r"squads/default\.yaml gateOwners\.techLeads: the regulated profile", texts(team))


def test_refuses_jira_only_smes_and_release_approvers_the_profile_may_come_from_the_config(tmp_path: Path) -> None:
    found = files(profile=None, owners={**FULL, "smes": ["jira:cards-sme"]}, approvers=("jira:rel",))
    root = checkout(tmp_path, found, CONFIG.format(profile="regulated", governance="", medium=""))
    loaded = load_platform(checkout_reader(root), CATALOGUE, profile=checkout_profile(root))
    assert re.search(r"platform\.yaml sharedTeams\.release\.approvers: the regulated profile", texts(loaded))
    assert re.search(r"squads/default\.yaml gateOwners\.smes: the regulated profile", texts(loaded))


def test_a_checkout_config_whose_profile_cannot_be_read_is_judged_as_regulated(tmp_path: Path) -> None:
    jira_po = files(profile=None, owners={**FULL, "productOwners": ["jira:acc-po"]})
    for n, config in enumerate(["profile: [\n", "profile: 3\n", "version: 1\n"]):
        root = checkout(tmp_path / f"r{n}", jira_po, config)
        loaded = load_platform(checkout_reader(root), CATALOGUE, profile=checkout_profile(root))
        assert re.search(r"gateOwners\.productOwners: the regulated profile", texts(loaded)), config
    # a config that leads outside the repository cannot be read either
    root = checkout(tmp_path / "linked", jira_po)
    (tmp_path / "outside.yaml").write_text("profile: lite\n")
    (root / ".harness/config.yaml").symlink_to(tmp_path / "outside.yaml")
    loaded = load_platform(checkout_reader(root), CATALOGUE, profile=checkout_profile(root))
    assert re.search(r"gateOwners\.productOwners: the regulated profile", texts(loaded))
    # no config at all and no profile in platform.yaml: not judged (nothing names a profile)
    bare = checkout(tmp_path / "bare", jira_po)
    assert checkout_profile(bare) is None
    assert load_platform(checkout_reader(bare), CATALOGUE, profile=None).problems == []


def test_takes_jira_entries_beside_a_github_login() -> None:
    owners = {
        "productOwners": ["jira:acc-po", "@acc-po"],
        "techLeads": ["@acc-tl", "jira:acc-tl"],
        "smes": ["jira:acc-sme", "acc-sme"],
    }
    found = load_platform(reader(files(profile="regulated", owners=owners, approvers=("@rel", "jira:rel"))), CATALOGUE)
    assert found.problems == []


def test_lite_is_unchanged_jira_only_owners_and_release_approvers_stay_valid() -> None:
    owners = {"productOwners": ["jira:acc-po"], "techLeads": ["jira:acc-tl"], "smes": ["jira:acc-sme"]}
    found = load_platform(reader(files(owners=owners, approvers=("jira:rel",))), CATALOGUE)
    assert found.problems == []


# --- platform-malformed.test.ts --------------------------------------------------------------------------------------


def test_a_platform_file_that_is_not_a_mapping_or_too_big_is_a_problem_and_no_squad_is_read(tmp_path: Path) -> None:
    listed = load_platform(reader({".harness/platform.yaml": "- a\n- b\n"}), CATALOGUE)
    assert (listed.squads, listed.platform) == ([], None)
    assert listed.problems
    # the checkout reader bounds what it reads
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness/platform.yaml").write_text(f"# {'x' * (3 * 1024 * 1024)}\n")
    big = checkout_reader(tmp_path)(".harness/platform.yaml")
    assert big.text is None and re.fullmatch(r"is over \d+ bytes", big.problem or "")
    where = load_platform(reader({}), CATALOGUE, where="develop")
    assert re.search(
        r"platform\.yaml is not on develop: approvers are read from there \(carried D-35\)", texts(where)
    )


def test_odd_squad_entries_and_squad_shapes_are_each_reported_never_raised() -> None:
    platform = "\n".join(
        [
            "version: 1",
            "id: payments",
            "name: Payments",
            "profile: lite",
            "repos: [{ name: payments-api, url: https://github.com/example/payments-api.git }]",
            "squads: [42, squads/odd.yaml, squads/scalar.yaml, squads/missing.yaml]",
            "sharedTeams: { release: { agents: [release-manager], instances: 1, approvers: ['@rel'] } }",
            "environments: [{ name: prod, tier: prod }]",
        ]
    )
    odd = "\n".join(
        [
            "id: odd",
            "platform: payments",
            "roster: not-a-mapping",
            "owns:",
            "  - { repo: 7, paths: [src/**] }",
            "  - { repo: payments-api, paths: not-a-list }",
            f"  - {{ repo: payments-api, paths: ['{'a/' * 120}', 5] }}",
        ]
    )
    found = load_platform(
        reader(
            {
                ".harness/platform.yaml": platform,
                ".harness/squads/odd.yaml": odd,
                ".harness/squads/scalar.yaml": "42\n",
            }
        ),
        CATALOGUE,
    )
    assert found.platform is not None
    every = texts(found)
    assert "missing.yaml" in every
    assert "scalar" in every
    assert "owns[2].paths[0]: over 200 characters" in every
    assert any("odd" in p.squads for p in found.problems)
    # a platform with problems is refused before any squad is used
    with pytest.raises(RefusedError, match=r"platform\.yaml on develop is invalid"):
        usable_squad(found, "odd", "develop")


# --- squad.test.ts: M05 test 3 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("what", "old", "new", "path"),
    [
        ("schema", "wipLimit: 2", "wipLimit: two", r"wipLimit"),
        (
            "unknown agent",
            "[critic, validator, security-reviewer]",
            "[critic, validator, security-reviewer, hacker]",
            r"roster\.reviewer\.agents.*hacker",
        ),
        ("role without agent", "[requirements-analyst, spec-author]", "[]", r"roster\.analyst\.agents"),
        ("no product owner", '  productOwners: ["@po"]', "  productOwners: []", r"gateOwners\.productOwners"),
        ("no tech lead", '  techLeads: ["@po", "@tl"]', "  techLeads: []", r"gateOwners\.techLeads"),
    ],
)
def test_rejects_a_broken_squad_with_the_path_of_each_error(
    tmp_path: Path, what: str, old: str, new: str, path: str
) -> None:
    found = files()
    assert old in found[SQUAD_FILE], what
    found[SQUAD_FILE] = found[SQUAD_FILE].replace(old, new)
    root = checkout(tmp_path, found, CONFIG.format(profile="lite", governance="", medium=""))
    with pytest.raises(UsageError) as refused:
        load_squad(root, CATALOGUE)
    assert re.search(path, str(refused.value)), what
    assert SQUAD_FILE in str(refused.value), what


def test_accepts_the_default_squad_init_writes(tmp_path: Path) -> None:
    root = checkout(tmp_path, files(), CONFIG.format(profile="lite", governance="", medium=""))
    squad = load_squad(root, CATALOGUE)
    assert (squad.squad, squad.platform) == ("default", "origin")
    assert squad.owners.product_owners == ("@po",)


@pytest.mark.parametrize(
    ("file", "old", "new"),
    [
        (".harness/platform.yaml", "sharedTeams:\n  release:", "sharedTeams:\n  - release:"),
        (".harness/platform.yaml", "sharedTeams:\n  release:", "sharedTeams:\n  release: x\n  other:"),
        (SQUAD_FILE, "wipLimit: 2\n", "wipLimit: 2\nmcpScope: x\n"),
        (SQUAD_FILE, "wipLimit: 2\n", "wipLimit: 2\nmcpScope: {atlassian: x}\n"),
    ],
)
def test_odd_shared_teams_and_mcp_scope_shapes_are_reported_never_raised(file: str, old: str, new: str) -> None:
    # upstream's optional chaining never throws on these (critic round 1, F-2)
    found = files()
    assert old in found[file]
    found[file] = found[file].replace(old, new)
    assert load_platform(reader(found), CATALOGUE).problems


def test_a_file_that_is_not_utf_8_is_a_problem_from_the_checkout_and_from_a_commit(tmp_path: Path) -> None:
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness/platform.yaml").write_bytes(b"id: \xff\xfe\n")
    assert checkout_reader(tmp_path)(".harness/platform.yaml") == Got(problem="is not UTF-8 text")
    subprocess.run([GIT, "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    subprocess.run([GIT, "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(
        [GIT, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "x"],
        cwd=tmp_path,
        check=True,
    )
    assert commit_reader(tmp_path, "HEAD")(".harness/platform.yaml") == Got(problem="is not UTF-8 text")


# --- mcp.test.ts, "the governance files' fail-closed reads" (`repoFile`, here in platform.py) ------------------------


def test_repo_file_refuses_an_unset_outside_missing_linked_out_non_file_or_oversized_path(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (tmp_path / "x.json").write_text("{}")
    (repo / "link.json").symlink_to(tmp_path / "x.json")
    (repo / "adir").mkdir()
    (repo / "big.json").write_text("x" * 64)

    def problem(f: str, max_bytes: int | None = None) -> str:
        got = repo_file(repo, f) if max_bytes is None else repo_file(repo, f, max_bytes)
        return got.problem or "ok"

    assert problem("") == "is not set"
    assert problem("../x.json") == "is outside the repository"
    assert problem("nope.json") == "does not exist"
    assert problem("link.json") == "links outside the repository"
    assert problem("adir") == "is not a file"
    assert problem("big.json", 10) == "is over 10 bytes"
    assert problem("big.json") == "ok"


def test_a_squad_file_that_cannot_be_read_is_not_a_listed_squad(tmp_path: Path) -> None:
    # upstream's load order: a squad without data is refused before its own problems (validator round 2, MINOR-4)
    root = checkout(
        tmp_path, {**files(), SQUAD_FILE: "id: [unclosed\n"}, CONFIG.format(profile="lite", governance="", medium="")
    )
    with pytest.raises(UsageError, match=r"squad default is not in \.harness/platform\.yaml: pick a squad it lists"):
        load_squad(root, CATALOGUE)
