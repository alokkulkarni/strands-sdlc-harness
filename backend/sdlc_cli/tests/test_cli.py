"""The `sdlc` command (D-50, D-51; REQ-APR-005, REQ-STA-003): its options, text and `--json` output and exit codes (0
ok, 1 refused, 2 invalid), over the `sdlc_state` functions it wraps.

Ported from sdlc-harness `21adf8c` `packages/cli/test/`: `edges.test.ts` 24, 89, 98, 163; `review.test.ts` 97, 159,
171, 179, 230; `plan-create.test.ts` 143; `audit.test.ts` 79; `plan-dag.test.ts` 91, 506; `gate-integrity.test.ts`
186, 275, 473, 506; `gate-verify-pending.test.ts`' ok line; `gates.test.ts` 1258's ok line; `plan-md.test.ts` 113's
printed lines; `plan-reopen` (gate-integrity 438's person-only half); `audit.test.ts` 34 and 41 through the command.
The functions' own cases are `sdlc_state`'s; these check what the command adds. `harness` reads `sdlc`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import pytest
from gate_hooks import CHG, drafted, replan, tool
from repo_fake import FakeHub
from scratch import IDENTITY, configure, git, put, read
from sdlc_cli.cli import run
from test_audit import RUN, chain, recorded
from test_branches import awaiting_requirements, three  # noqa: F401 - the three-level change reopen's case uses
from test_merge_levels import reviewed
from test_merge_request import NODE, NODE_BRANCH, awaiting
from test_plan_md import extended, planned  # noqa: F401 - the fixtures plan md's cases use
from test_plan_reopen import done, frozen  # noqa: F401 - the fixture and helper reopen's cases use

# the earlier model (one change branch and PR) its cases test: plan_fixtures.earlier_model
pytestmark = pytest.mark.usefixtures("earlier_model")

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def a_persons_terminal(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A person's own terminal: no agent's run, CI or Claude Code session, no squad session and no Actions actor."""
    for name in (
        "HARNESS_RUN_AGENT",
        "CI",
        "GITHUB_ACTIONS",
        "CLAUDECODE",
        "HARNESS_SQUAD_SESSION_ID",
        "GITHUB_ACTOR",
        "GITHUB_BASE_REF",
    ):
        monkeypatch.delenv(name, raising=False)
    yield


class Result:
    def __init__(self, code: int, lines: list[str]) -> None:
        self.code = code
        self.out = "\n".join(lines)

    @property
    def json(self) -> Any:
        return json.loads(self.out)


def sdlc(repo: Path, *args: str, hub: FakeHub | None = None, stdin: str | None = None) -> Result:
    lines: list[str] = []
    code = run(
        ["--cwd", str(repo), *args],
        out=lines.append,
        github=hub or FakeHub(),
        stdin=None if stdin is None else (lambda: stdin),
    )
    return Result(code, lines)


def scratch(base: Path, *, remote: bool = False) -> tuple[Path, Path | None]:
    repo = base / "repo"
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


INIT = ("init", "--approver", "@o")


def land(repo: Path) -> None:
    git(repo, "switch", "-q", "develop")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: onboard sdlc-harness")
    if git(repo, "remote"):
        git(repo, "push", "-q", "origin", "develop")


# --- the command ---------------------------------------------------------------------------------------------------


# edges.test.ts 163
def test_prints_help_with_exit_0_and_rejects_unknown_commands_and_options_with_exit_2(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    for args in (["--help"], ["plan", "--help"], ["gate", "verify", "--help"]):
        r = sdlc(repo, *args)
        assert r.code == 0, args
        assert "usage: sdlc" in r.out
    for args in (["frobnicate"], ["plan", "create"], ["plan"], ["init", "--frob"], ["gate", "record", "--gate", "x"]):
        r = sdlc(repo, *args)
        assert r.code == 2, args
        assert r.out.startswith("error: "), r.out
    top = sdlc(repo, "--help").out
    assert all(c in top for c in ("init", "plan", "gate", "audit"))
    plan_help = sdlc(repo, "plan", "--help").out
    assert all(c in plan_help for c in ("status", "validate", "md", "reopen", "abandon"))
    assert "next" not in plan_help.split("{", 1)[1].split("}", 1)[0]  # no `sdlc plan next` (D-51)
    gate_help = sdlc(repo, "gate", "--help").out
    assert all(c in gate_help for c in ("verify", "record"))
    assert "verify" in sdlc(repo, "audit", "--help").out


# review.test.ts 171
def test_json_errors_are_json_with_ok_false_and_the_exit_code(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    r = sdlc(repo, "plan", "validate", "--json")
    assert r.code == 2
    assert r.json["ok"] is False
    assert r.json["code"] == 2
    assert "no active change" in r.json["error"]
    bad = sdlc(repo, "frobnicate", "--json")
    assert (bad.code, bad.json["ok"], bad.json["code"]) == (2, False, 2)


def test_outside_a_git_repository_is_invalid_usage(tmp_path: Path) -> None:
    r = sdlc(tmp_path, "plan", "status")
    assert r.code == 2
    assert r.out == f"error: {tmp_path} is not inside a git repository"


def test_an_unexpected_error_is_invalid_input_without_a_stack_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _ = scratch(tmp_path)

    def boom(*_: object, **__: object) -> None:
        raise ValueError("bad data")

    monkeypatch.setattr("sdlc_cli.cli.audit_verify", boom)
    r = sdlc(repo, "audit", "verify")
    assert (r.code, r.out) == (2, "error: bad data")


def test_a_git_failure_is_refused_with_exit_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sdlc_state.checkout import GitError

    repo, _ = scratch(tmp_path)

    def fails(*_: object, **__: object) -> None:
        raise GitError(["push"], "rejected")

    monkeypatch.setattr("sdlc_cli.cli.audit_verify", fails)
    r = sdlc(repo, "audit", "verify", "--json")
    assert r.code == 1
    assert r.json == {"ok": False, "error": "error: git push: rejected", "code": 1}


# review.test.ts 230
def test_the_sdlc_entry_point_runs_the_command() -> None:
    [ep] = [e for e in entry_points(group="console_scripts") if e.name == "sdlc"]
    assert ep.value == "sdlc_cli.cli:main"
    done_ = subprocess.run(
        [sys.executable, "-m", "sdlc_cli", "--help"], capture_output=True, text=True, check=False, cwd=REPO_ROOT
    )
    assert done_.returncode == 0
    assert "usage: sdlc" in done_.stdout
    unknown = subprocess.run(
        [sys.executable, "-m", "sdlc_cli", "frobnicate"], capture_output=True, text=True, check=False, cwd=REPO_ROOT
    )
    assert unknown.returncode == 2


# --- sdlc init -------------------------------------------------------------------------------------------------------


def test_init_prints_what_it_wrote_the_mode_and_the_branches(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    r = sdlc(repo, *INIT)
    assert r.code == 0, r.out
    assert r.out.splitlines() == [
        "wrote .harness/config.yaml",
        "wrote .harness/platform.yaml",
        "wrote .harness/squads/default.yaml",
        "wrote .gitignore",
        "enforcement: harness-fallback (no origin: the gates are the harness's own until it is on GitHub)",
        "integration branch develop: created from main",
        "state branch harness-state: created",
        "next:",
        "  - commit the written files to develop through a reviewed PR",
    ]
    again = sdlc(repo, *INIT[:1], "--json")
    assert again.code == 0
    assert again.json["written"] == []
    assert again.json["integrationBranch"] == {"name": "develop", "created": False}
    assert again.json["enforcement"] == "harness-fallback"
    put(repo, ".harness/squads/default.yaml", "# mine\n" + read(repo, ".harness/squads/default.yaml"))
    kept = sdlc(repo, "init")
    assert "kept .harness/squads/default.yaml (differs from what init writes; not overwritten)" in kept.out


def test_init_on_github_records_the_mode_and_reports_prod_without_reviewers(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    bare = tmp_path / "gh.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    git(repo, "remote", "add", "origin", "https://github.com/acme/web.git")
    git(repo, "config", f"url.{bare}.insteadOf", "https://github.com/acme/web.git")
    git(repo, "push", "-q", "origin", "main")
    r = sdlc(repo, *INIT, "--json", hub=FakeHub(protection={"develop": True}, prod_reviewers_set=False))
    assert r.code == 0, r.out
    assert r.json["enforcement"] == "github"
    assert r.json["github"] == {"owner": "acme", "ownerType": "organization", "enforcement": "github"}
    [warning] = r.json["warnings"]
    assert "prod environment has no required reviewers" in warning
    public = sdlc(repo, "init", hub=FakeHub(private=False))
    assert public.code == 0  # the config has its block: GitHub is not asked again


def test_init_refuses_a_public_repository_without_branch_protection_with_exit_1(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    bare = tmp_path / "gh.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    git(repo, "remote", "add", "origin", "git@github.com:acme/web.git")
    git(repo, "config", f"url.{bare}.insteadOf", "git@github.com:acme/web.git")
    git(repo, "push", "-q", "origin", "main")
    r = sdlc(repo, *INIT, "--json", hub=FakeHub(private=False, protection={"develop": False}))
    assert r.code == 1
    assert r.json["ok"] is False
    assert r.json["error"].startswith("refused: acme/web is public and develop has no branch protection")
    assert not (repo / ".harness").exists()


# edges.test.ts 89
def test_init_rejects_a_first_run_without_approvers_and_an_invalid_existing_config(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    first = sdlc(repo, "init")
    assert first.code == 2
    assert "--approver" in first.out
    put(repo, ".harness/config.yaml", "version: 1\nprofile: chaos\n")
    r = sdlc(repo, *INIT)
    assert r.code == 2
    assert "config.yaml is invalid" in r.out


# edges.test.ts 98
def test_init_accepts_several_people_per_gate_and_refuses_a_malformed_approvers(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    bad = sdlc(repo, "init", "--approvers", "specFreeze")
    assert bad.code == 2
    assert "--approvers expects key=@user pairs, got specFreeze" in bad.out
    ok = sdlc(repo, "init", "--approvers", "specFreeze=@a+@b,prodRelease=@c", "--json")
    assert ok.code == 0, ok.out


# review.test.ts 179
def test_init_rejects_unknown_approver_keys_and_warns_when_options_conflict_with_an_existing_config(
    tmp_path: Path,
) -> None:
    repo, _ = scratch(tmp_path)
    unknown = sdlc(repo, "init", "--approvers", "specfreeze=@a,prodRelease=@b")
    assert unknown.code == 2
    assert "unknown approver key: specfreeze" in unknown.out
    assert sdlc(repo, *INIT).code == 0
    r = sdlc(repo, "init", "--profile", "regulated", "--json")
    assert r.code == 0
    [warning] = r.json["warnings"]
    assert warning.startswith("config exists") and "--profile" in warning
    assert "warning: config exists" in sdlc(repo, "init", "--profile", "regulated").out


# review.test.ts 97 (--integration-branch), plan-create.test.ts 143
def test_init_refuses_an_integration_branch_that_is_no_branch_name_or_main(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    assert sdlc(repo, *INIT, "--integration-branch", "bad..name").code == 2
    main = sdlc(repo, *INIT, "--integration-branch", "main")
    assert main.code == 2
    assert "integration branch cannot be main" in main.out
    assert sdlc(repo, *INIT, "--profile", "chaos").code == 2


# edges.test.ts 24
def test_a_second_clone_tracks_develop_and_harness_state_from_origin_and_writes_nothing(tmp_path: Path) -> None:
    repo, origin = scratch(tmp_path, remote=True)
    assert sdlc(repo, *INIT).code == 0
    land(repo)
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(origin), str(clone))
    configure(clone, "C", "c@example.invalid")
    git(clone, "switch", "-q", "develop")
    git(clone, "branch", "-q", "-D", "main")
    r = sdlc(clone, *INIT, "--json")
    assert r.code == 0, r.out
    assert r.json["written"] == []
    assert r.json["stateBranch"] == {"name": "harness-state", "created": False}
    assert git(clone, "rev-parse", "harness-state") == git(origin, "rev-parse", "harness-state")  # type: ignore[arg-type]


# review.test.ts 159
def test_init_works_in_a_single_branch_clone(tmp_path: Path) -> None:
    repo, origin = scratch(tmp_path, remote=True)
    assert sdlc(repo, *INIT).code == 0
    land(repo)
    single = tmp_path / "single"
    git(tmp_path, "clone", "-q", "--single-branch", "-b", "develop", str(origin), str(single))
    configure(single, "S", "s@example.invalid")
    r = sdlc(single, "init", "--json")
    assert r.code == 0, r.out
    assert r.json["stateBranch"] == {"name": "harness-state", "created": False}


# audit.test.ts 79
def test_init_git_ignores_the_local_audit_buffer(tmp_path: Path) -> None:
    repo, _ = scratch(tmp_path)
    assert sdlc(repo, "init", "--profile", "lite", "--approver", "@a").code == 0
    assert ".harness/audit/" in read(repo, ".gitignore").splitlines()


# --- sdlc plan validate and status -----------------------------------------------------------------------------------


# plan-dag.test.ts 91
def test_plan_validate_passes_a_created_plan_and_reports_rule_violations_with_exit_1(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    ok = sdlc(repo, "plan", "validate")
    assert ok.code == 0, ok.out
    assert ok.out.startswith("CHG-0001: plan valid (") and ok.out.endswith(" nodes)")
    assert sdlc(repo, "plan", "validate", "--json").json == {"ok": True, "changeId": "CHG-0001", "issues": []}

    def cycle(p: Any) -> None:
        p["nodes"][0]["dependsOn"] = [p["nodes"][-1]["id"]]

    replan(repo, cycle)
    bad = sdlc(repo, "plan", "validate")
    assert bad.code == 1
    assert "cycle" in bad.out
    assert not bad.out.startswith("refused")
    j = sdlc(repo, "plan", "validate", "--json")
    assert (j.code, j.json["ok"], j.json["code"]) == (1, False, 1)
    assert {"rule", "path", "message"} <= set(j.json["issues"][0])


# plan-dag.test.ts 506
def test_plan_status_prints_the_change_and_a_line_per_node(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    r = sdlc(repo, "plan", "status")
    assert r.code == 0, r.out
    lines = r.out.splitlines()
    branch = git(repo, "branch", "--show-current")
    assert lines[0] == f"CHG-0001 on {branch}  (spec not frozen)"
    assert lines[1].startswith("N01-clarify") and "pending" in lines[1] and "orchestrator" in lines[1]
    assert any("human: " in line for line in lines[1:])
    j = sdlc(repo, "plan", "status", "--json").json
    assert j["ok"] is True
    assert j["changeId"] == "CHG-0001"
    assert j["counts"] == {"pending": len(j["nodes"])}
    assert "abandonment" not in j


# --- sdlc plan md, reopen and abandon --------------------------------------------------------------------------------


# plan-md.test.ts 113 (the printed lines)
def test_plan_md_prints_what_it_wrote_kept_and_removed(extended: Callable[..., Path]) -> None:  # noqa: F811
    repo = extended()
    r = sdlc(repo, "plan", "md", "--agent", "orchestrator", "--run-id", "o1")
    assert r.code == 0, r.out
    spec = "docs/specs/CHG-0001"
    assert r.out.splitlines() == [
        f"wrote {spec}/plan.md",
        f"wrote {spec}/plan/N07-build-java.md",
        f"wrote {spec}/plan/N08-build-react.md",
    ]
    again = sdlc(repo, "plan", "md", "--agent", "orchestrator", "--run-id", "o1", "--json")
    assert again.json["kept"] == [f"{spec}/plan/N07-build-java.md", f"{spec}/plan/N08-build-react.md"]
    assert (
        "kept docs/specs/CHG-0001/plan/N07-build-java.md (a coder's text)"
        in sdlc(repo, "plan", "md", "--agent", "orchestrator", "--run-id", "o1").out
    )


def test_plan_md_before_the_plan_is_extended_is_refused(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    r = sdlc(repo, "plan", "md", "--agent", "orchestrator", "--run-id", "o1")
    assert r.code == 1
    assert r.out.startswith("refused: the plan has no nodes past phase 2")


# gate-integrity.test.ts 394 and 438 (the command's halves)
def test_plan_reopen_prints_the_node_its_superseded_verdicts_and_dependants(frozen: Path) -> None:  # noqa: F811
    repo = frozen
    done(repo, "N06-design", "d")
    done(repo, "N07-tests", "t")
    attempts = json.loads(read(repo, f"{CHG}/plan.json"))["nodes"]
    kept = next(n for n in attempts if n["id"] == "N06-design").get("attempts", 0)
    r = sdlc(repo, "plan", "reopen", "N06-design", "--reason", "CVE fix")
    assert r.code == 0, r.out
    lines = r.out.splitlines()
    assert lines[0] == f"N06-design reopened: pending, attempts kept ({kept}); reason: CVE fix"
    assert lines[1] == f"  superseded verdict: {CHG}/verdicts/history/N06-design.critic-verdict.superseded-1.json"
    assert lines[2].startswith("  N07-tests depends on it and stays complete")
    assert lines[-1].startswith("next: ")
    missing = sdlc(repo, "plan", "reopen", "N07-tests")
    assert missing.code == 2
    assert "--reason" in missing.out


@pytest.mark.parametrize(
    ("env", "where"),
    [
        ("HARNESS_RUN_AGENT", "an agent's run (HARNESS_RUN_AGENT is set)"),
        ("CI", "CI"),
        ("CLAUDECODE", "a Claude Code session (CLAUDECODE is set)"),
    ],
)
def test_a_persons_reopen_is_refused_in_an_agents_run_ci_or_a_claude_code_session(
    frozen: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    env: str,
    where: str,
) -> None:
    repo = frozen
    done(repo, "N06-design", "d")
    monkeypatch.setenv(env, "1")
    r = sdlc(repo, "plan", "reopen", "N06-design", "--reason", "CVE fix")
    assert r.code == 1
    assert r.out == f"refused: reopening a node is a person's, in their own terminal: not in {where}"
    monkeypatch.delenv(env)
    assert sdlc(repo, "plan", "reopen", "N06-design", "--reason", "CVE fix").code == 0


def test_a_three_level_writer_node_goes_back_to_its_branches_in_an_agents_run_and_no_other_node_does(
    three: Callable[..., Path],  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # branches.test.ts:1045 through the command: a node that is no writer keeps the person's form, refused in an
    # agent's run, and --conflict does not get past it; a writer node of a three-level change is the orchestrator's
    repo, _ = awaiting_requirements(three, tmp_path / "run")
    monkeypatch.setenv("HARNESS_RUN_AGENT", "1")
    refused = sdlc(repo, "plan", "reopen", "N01-clarify", "--reason", "a follow-up question")
    assert refused.code == 1
    assert refused.out == (
        "refused: reopening a node is a person's, in their own terminal: "
        "not in an agent's run (HARNESS_RUN_AGENT is set)"
    )
    no_writer = sdlc(repo, "plan", "reopen", "N01-clarify", "--reason", "x", "--conflict")
    assert no_writer.code == 1
    assert "N01-clarify is not a writer node" in no_writer.out
    r = sdlc(repo, "plan", "reopen", "N02-requirements", "--run-id", "r-2")
    assert r.code == 0, r.out
    lines = r.out.splitlines()
    assert lines[0].startswith("N02-requirements reopened on feature/")
    assert "(r-2); running, attempts kept" in lines[0]
    assert lines[-1] == "next: its run takes N02-requirements on its branch; its gates are reviewed again"
    assert sdlc(repo, "plan", "status", "--json").code == 0


def test_reopen_forms_of_a_three_level_change_are_refused_on_a_two_level_one(frozen: Path) -> None:  # noqa: F811
    repo = frozen
    done(repo, "N06-design", "d")
    r = sdlc(repo, "plan", "reopen", "N06-design", "--conflict", "--refreeze")
    assert r.code == 2
    r = sdlc(repo, "plan", "reopen", "N06-design", "--conflict")
    assert r.code == 1
    assert "is not a three-level change" in r.out
    assert sdlc(repo, "plan", "reopen", "N06-design", "--lease", "x").code == 2
    assert "--lease takes whole minutes, not 0" in sdlc(repo, "plan", "reopen", "N06-design", "--lease", "0").out


def test_plan_abandon_prints_who_why_and_what_is_left(change: Callable[..., Path]) -> None:
    repo = change()
    branch = git(repo, "branch", "--show-current")
    assert sdlc(repo, "plan", "abandon").code == 2
    r = sdlc(repo, "plan", "abandon", "--reason", "superseded by CHG-0002")
    assert r.code == 0, r.out
    lines = r.out.splitlines()
    assert lines[0].startswith("CHG-0001 abandoned by dev (") and lines[0].endswith("): superseded by CHG-0002")
    assert any(f"git branch -D {branch}" in line for line in lines[1:])
    status = sdlc(repo, "plan", "status")
    assert "abandoned by dev" in status.out.splitlines()[1]
    assert sdlc(repo, "plan", "status", "--json").json["abandonment"]["by"] == "dev"
    refused = sdlc(repo, "plan", "abandon", "--reason", "again", hub=FakeHub(unreadable=True))
    assert refused.code == 1


# --- sdlc gate verify and record -------------------------------------------------------------------------------------


def clarified(repo: Path, verdict: str) -> None:
    v = tool("orchestrator", verdict=verdict)
    if verdict == "fail":
        v["findings"] = [{"id": "F-1", "severity": "major", "message": "Q1 is not answered"}]
    r = sdlc(repo, "gate", "record", "--node", "N01-clarify", "--gate", "clarified", stdin=json.dumps(v))
    assert r.code == 0, r.out
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", f"chore(harness): clarified {verdict} (fixture)")


# gate-integrity.test.ts 186, gates.test.ts 1258
def test_gate_verify_names_each_failure_with_exit_1_and_says_ok_when_everything_holds(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    ok = sdlc(repo, "gate", "verify")
    assert (ok.code, ok.out) == (0, "gate verify: ok"), ok.out
    assert sdlc(repo, "gate", "verify", "--json").json == {"ok": True, "failures": []}
    clarified(repo, "fail")
    for args in (["--gate", "clarified"], []):
        r = sdlc(repo, "gate", "verify", *args)
        assert r.code == 1, r.out
        assert "✗ N01-clarify.clarified: the verdict is fail" in r.out
        assert "gate verify: ok" not in r.out
    j = sdlc(repo, "gate", "verify", "--json")
    assert (j.json["ok"], j.json["code"]) == (False, 1)
    assert any("N01-clarify.clarified" in f for f in j.json["failures"])


# checks-drift-cli.test.ts:104 and :281 (carried D-54): a whole-change verify also compares the config with GitHub;
# lite's items are warnings (verify passes), regulated's failures, and notes go to --json only; one gate reads nothing
def test_gate_verify_reports_the_drift_of_a_whole_change_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sdlc_state.checks_drift import Drift

    repo = drafted(tmp_path)
    calls: list[Path] = []
    found = Drift([], ["github: develop has no branch protection on GitHub: protect it"], ["github: release/* note"])

    def drift(root: Path, github: Any, *, catalogue: Any) -> Drift:
        calls.append(root)
        return found

    monkeypatch.setattr("sdlc_cli.cli.verify_drift", drift)
    ok = sdlc(repo, "gate", "verify")
    assert (ok.code, ok.out) == (
        0,
        "warning: github: develop has no branch protection on GitHub: protect it\ngate verify: ok",
    ), ok.out
    assert sdlc(repo, "gate", "verify", "--json").json == {
        "ok": True,
        "failures": [],
        "warnings": found.warnings,
        "notes": found.notes,
    }
    found = Drift(["github: develop has no branch protection on GitHub: protect it"], [], ["github: release/* note"])
    bad = sdlc(repo, "gate", "verify")
    assert (bad.code, bad.out) == (1, "✗ github: develop has no branch protection on GitHub: protect it"), bad.out
    j = sdlc(repo, "gate", "verify", "--json").json
    assert (j["ok"], j["failures"], j["notes"]) == (False, found.failures, found.notes)
    # a gate's failure and lite's warnings together: the failures, then the warnings
    found = Drift([], ["github: develop has no branch protection on GitHub: protect it"], [])
    clarified(repo, "fail")
    both = sdlc(repo, "gate", "verify")
    assert both.code == 1
    assert both.out.splitlines()[-1] == "warning: github: develop has no branch protection on GitHub: protect it"
    assert both.out.startswith("✗ N01-clarify.clarified: the verdict is fail")
    calls.clear()
    assert sdlc(repo, "gate", "verify", "--gate", "clarified").code == 1
    assert calls == []


# gate-verify-pending (the ok line), gate-integrity.test.ts 473
def test_gate_verify_with_a_gate_says_what_is_still_pending_and_refuses_a_name_that_is_no_gate(
    tmp_path: Path,
) -> None:
    repo = drafted(tmp_path)
    r = sdlc(repo, "gate", "verify", "--gate", "clarified")
    assert r.code == 0, r.out
    assert r.out.startswith("gate verify: ok (") and r.out != "gate verify: ok (clarified)"
    assert sdlc(repo, "gate", "verify", "--gate", "clarified", "--json").json["notes"]
    chain_only = sdlc(repo, "gate", "verify", "--gate", "chain")
    assert (chain_only.code, chain_only.out) == (0, "gate verify: ok (chain)")
    for g in ("validator-verdict", "critic", "evidence"):
        bad = sdlc(repo, "gate", "verify", "--gate", g)
        assert bad.code == 2, g
        assert f"--gate {g} is no gate: one of " in bad.out
    skip = sdlc(repo, "gate", "verify", "--skip-gate", "security")
    assert skip.code == 2
    assert "--skip-gate takes only evidence-complete" in skip.out
    both = sdlc(repo, "gate", "verify", "--skip-gate", "evidence-complete", "--gate", "clarified")
    assert both.code == 2
    assert "--skip-gate and --gate do not go together" in both.out
    assert sdlc(repo, "gate", "verify", "--skip-gate", "evidence-complete").code == 0


# gates.ts levelVerify through the command (cli.ts gate verify --node/--phase): one level whole, its own ok line
def test_gate_verify_node_or_phase_verifies_one_level_of_a_three_level_change(
    three: Callable[..., Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    repo, _ = reviewed(three, tmp_path / "run")
    ok = sdlc(repo, "gate", "verify", "--node", "N02-requirements")
    assert (ok.code, ok.out) == (0, "gate verify: ok (node N02-requirements)"), ok.out
    phase = sdlc(repo, "gate", "verify", "--phase", "1")
    assert phase.code == 1
    assert "✗ N02-requirements is running: every writer node of" in phase.out
    with_gate = sdlc(repo, "gate", "verify", "--node", "N02-requirements", "--gate", "critic-verdict")
    assert (with_gate.code, with_gate.out) == (2, "error: --node and --phase verify one level whole: no --gate")
    both = sdlc(repo, "gate", "verify", "--node", "N02-requirements", "--phase", "1")
    assert both.code == 2
    assert "a node or a phase, not both" in both.out


def test_gate_verify_node_is_refused_on_a_two_level_change(tmp_path: Path) -> None:
    r = sdlc(drafted(tmp_path), "gate", "verify", "--node", "N01-clarify")
    assert r.code == 1
    assert r.out.startswith("refused: gate verify --node is for a three-level change")


def test_gate_record_from_stdin_prints_the_verdict_and_its_path(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    r = sdlc(
        repo, "gate", "record", "--node", "N01-clarify", "--gate", "clarified", stdin=json.dumps(tool("orchestrator"))
    )
    assert r.code == 0, r.out
    assert r.out == f"recorded clarified = pass on N01-clarify ({CHG}/verdicts/N01-clarify.clarified.json)"
    j = sdlc(
        repo,
        "gate",
        "record",
        "--node",
        "N01-clarify",
        "--gate",
        "clarified",
        "--json",
        stdin=json.dumps(tool("orchestrator")),
    ).json
    assert (j["ok"], j["path"], j["verdict"]) == (True, f"{CHG}/verdicts/N01-clarify.clarified.json", "pass")


# gate-integrity.test.ts 275
def test_gate_record_file_reads_the_verdict_from_a_file_in_the_checkout(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    put(repo, ".harness/tmp/verdict.json", json.dumps(tool("orchestrator")))
    args = ("gate", "record", "--node", "N01-clarify", "--gate", "clarified")
    r = sdlc(repo, *args, "--file", ".harness/tmp/verdict.json")
    assert r.code == 0, r.out
    assert json.loads(read(repo, f"{CHG}/verdicts/N01-clarify.clarified.json"))["verdict"] == "pass"
    outside = tmp_path / "elsewhere" / "v.json"
    outside.parent.mkdir()
    outside.write_text(json.dumps(tool("orchestrator")))
    os.symlink(outside, repo / "linked.json")
    for file, why in (
        (str(outside), "is outside the checkout"),
        ("linked.json", "is outside the checkout"),
        ("nope.json", "nope.json not found"),
    ):
        bad = sdlc(repo, *args, "--file", file)
        assert bad.code == 2, file
        assert why in bad.out
    with_pr = sdlc(repo, *args, "--human", "--pr", "7", "--file", ".harness/tmp/verdict.json")
    assert with_pr.code == 2
    assert "--file gives the verdict JSON, not with --pr or a Jira --ref" in with_pr.out
    jira = sdlc(repo, *args, "--human", "--ref", "jira:ABC-1", "--file", ".harness/tmp/verdict.json")
    assert jira.code == 2


# gate-integrity.test.ts 506
def test_gate_record_refuses_no_json_object_and_a_file_that_is_a_folder_or_over_1_mib(tmp_path: Path) -> None:
    repo = drafted(tmp_path)
    args = ("gate", "record", "--node", "N01-clarify", "--gate", "clarified")
    r = sdlc(repo, *args, stdin="[1]")
    assert r.code == 2
    assert "is not a JSON object" in r.out
    put(repo, ".harness/tmp/big.json", " " * (1024 * 1024 + 1))
    put(repo, ".harness/tmp/dir/x", "x")
    for file, why in (
        (".harness/tmp/big.json", "is 1048577 bytes; a verdict file is at most 1048576"),
        (".harness/tmp/dir", "is not a regular file"),
    ):
        bad = sdlc(repo, *args, "--file", file)
        assert bad.code == 2, file
        assert why in bad.out
    assert sdlc(repo, *args, "--human", "--pr", "x").code == 2
    assert "--pr takes a pull request number" in sdlc(repo, *args, "--human", "--pr", "0").out


def test_gate_record_reads_a_persons_approval_from_a_pull_request_without_stdin(tmp_path: Path) -> None:
    repo = drafted(tmp_path)

    def no_stdin() -> str:
        raise AssertionError("stdin read")

    lines: list[str] = []
    code = run(
        ["--cwd", str(repo), "gate", "record", "--node", "N02-requirements", "--gate", "x", "--human", "--pr", "7"],
        out=lines.append,
        github=FakeHub(),
        stdin=no_stdin,
    )
    assert code == 1  # refused by the library, never by reading stdin
    assert lines == ["refused: N02-requirements has no gate x"]


# --- sdlc audit verify -----------------------------------------------------------------------------------------------


# audit.test.ts 34, 41, 56
def test_audit_verify_dir_checks_a_worker_runs_chains_on_the_run_volume(tmp_path: Path) -> None:
    """Owner 2026-12-23: a worker run's chain is on the run volume; `--dir` names its audit folder."""
    from sdlc_state.audit import RunChain

    repo, _ = scratch(tmp_path)
    volume = tmp_path / "volume"
    RunChain.on_volume(volume, "SQS-1", "run-7").append({"event": "decision"})
    ok = sdlc(repo, "audit", "verify", "--dir", str(volume / "audit"))
    assert (ok.code, ok.out) == (0, "audit verify: ok (1 records in 1 files)")
    inside = repo / "sub"
    inside.mkdir()
    RunChain.on_volume(inside, "SQS-1", "run-8").append({"event": "decision"})
    lines: list[str] = []
    rel = run(["--cwd", str(inside), "audit", "verify", "--dir", "audit"], out=lines.append, github=FakeHub())
    assert (rel, lines) == (0, ["audit verify: ok (1 records in 1 files)"])  # relative to --cwd, as --file is
    assert sdlc(repo, "audit", "verify", "--dir", str(tmp_path / "nothing")).code == 1


def test_audit_verify_says_ok_with_the_counts_and_names_each_broken_link_with_exit_1(tmp_path: Path) -> None:
    repo, _ = recorded(tmp_path)
    ok = sdlc(repo, "audit", "verify")
    assert (ok.code, ok.out) == (0, "audit verify: ok (3 records in 1 files)")
    assert sdlc(repo, "audit", "verify", "--json").json == {"ok": True, "files": 1, "records": 3}
    lines = read(repo, RUN).splitlines()
    put(repo, RUN, "\n".join([lines[0], lines[2], lines[1]]) + "\n")
    bad = sdlc(repo, "audit", "verify")
    assert bad.code == 1
    assert bad.out.startswith("✗ ")
    j = sdlc(repo, "audit", "verify", "--json").json
    assert (j["ok"], j["code"], j["files"]) == (False, 1, 1)
    assert j["failures"]
    put(repo, RUN, chain(2))
    assert sdlc(repo, "audit", "verify").code == 0


# pr-levels.test.ts:441: plan status names each PR waiting for a person, with the command
def test_plan_status_names_the_prs_waiting_for_a_person(
    three: Callable[..., Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    repo, _, _ = awaiting(three, tmp_path / "run")
    r = sdlc(repo, "plan", "status")
    assert r.code == 0, r.out
    assert (
        f"waiting for a person: node PR #1 ({NODE}, {NODE_BRANCH}): gh pr review 1 --approve; then merge_request "
        "merges it" in r.out
    )
    assert sdlc(repo, "plan", "status", "--json").json["waiting"] == [
        {"level": "node", "pr": 1, "branch": NODE_BRANCH, "node": NODE}
    ]
