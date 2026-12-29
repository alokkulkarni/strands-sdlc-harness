"""plan create (REQ-ORC-003, REQ-ORC-007, REQ-ORC-008; carried SDD 02 §1, §3, §6, §8; sdlc-harness D-26, D-28).

Ported from sdlc-harness `21adf8c` `packages/cli/test/plan-create.test.ts`, `review.test.ts` and `edges.test.ts`.
Upstream onboards with `harness init` and drives the CLI; `sdlc init` is the last M04 PR and plan create is a library
function (D-51), so `onboard` writes the files sdlc-harness's init wrote at `21adf8c` and the cases call `plan_create`.
Upstream's exit code 2 is `UsageError`, 1 is `RefusedError` (or git's own `GitError`). `plan/port-ledger-m04.md` maps
every case.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from init_files import FULL, NO_SMES
from scratch import IDENTITY, STATE, configure, git, onboarded, put, read
from sdlc_core.plan import validate_plan
from sdlc_core.schemas import validate_schema
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.git import GitError
from sdlc_state.plan_create import PlanCreateOptions, PlanCreateResult, plan_create

REPO = Path(__file__).resolve().parents[3]
CATALOGUE = load_catalogue(REPO / "definitions")
AGENTS = sorted(CATALOGUE.agents)


@pytest.fixture
def onboard(tmp_path: Path) -> Callable[..., tuple[Path, Path | None]]:
    """A repository after `harness init` and its landing on the integration branch (`landInit`)."""
    count = 0

    def make(**options: Any) -> tuple[Path, Path | None]:
        nonlocal count
        count += 1
        return onboarded(tmp_path / f"scratch-{count}", **options)

    return make


@pytest.fixture
def clone_of(tmp_path: Path) -> Callable[[Path], Path]:
    def make(origin: Path) -> Path:
        repo = tmp_path / "clone" / "repo"
        repo.parent.mkdir(parents=True)
        git(repo.parent, "clone", "-q", str(origin), str(repo))
        configure(repo, "Clone", "clone@example.invalid")
        return repo

    return make


@pytest.fixture(autouse=True)
def no_actor(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("GITHUB_ACTOR", raising=False)
    yield


def create(repo: Path, title: str = "X", **options: Any) -> PlanCreateResult:
    return plan_create(repo, PlanCreateOptions(title=title, **options), catalogue=CATALOGUE)


def plan(repo: Path, change: str) -> Any:
    return json.loads(read(repo, f".harness/changes/{change}/plan.json"))


def counter(origin: Path) -> str:
    return git(origin, "show", f"{STATE}:ids/next-change-id")


def phases(p: Any) -> list[str]:
    return [n["phase"] for n in p["nodes"]]


# --- plan-create.test.ts ---------------------------------------------------------------------------------------------


def test_allocates_chg_0001_cuts_the_feature_branch_from_develop_and_writes_a_valid_greenfield_plan(
    onboard: Callable[..., tuple[Path, Path]],
) -> None:
    repo, origin = onboard()
    r = create(repo, "Add account statements!")
    assert (r.change_id, r.branch) == ("CHG-0001", "feature/CHG-0001-add-account-statements")
    assert git(repo, "branch", "--show-current") == "feature/CHG-0001-add-account-statements"
    assert git(repo, "merge-base", "HEAD", "origin/develop") == git(repo, "rev-parse", "origin/develop")

    p = plan(repo, "CHG-0001")
    assert validate_plan(p, agents=AGENTS).issues == []
    assert {k: p[k] for k in ("baseBranch", "mode", "profile", "squad", "specFreeze", "intent", "status")} == {
        "baseBranch": "develop",
        "mode": "greenfield",
        "profile": "lite",
        "squad": "default",
        "specFreeze": None,
        "intent": None,
        "status": "active",
    }
    # sdlc-design is enabled and drawio-architect is in the roster, so the solution architecture comes right after the
    # requirements and the spec follows it; it is numbered after the freeze
    assert [[n["id"], n["phase"], n["kind"], n.get("agent") or n.get("approvers")] for n in p["nodes"]] == [
        ["N01-clarify", "0", "agent", "orchestrator"],
        ["N02-requirements", "1", "agent", "requirements-analyst"],
        ["N03-spec", "2", "agent", "spec-author"],
        ["N04-spec-freeze", "2", "human-gate", ["@po", "@tl"]],
        ["N05-solution-arch", "2", "agent", "drawio-architect"],
    ]
    assert p["nodes"][2]["dependsOn"] == ["N02-requirements", "N05-solution-arch"]
    assert p["nodes"][2]["inputs"] == [
        "docs/specs/CHG-0001/requirements.md",
        "docs/architecture/",
        "docs/knowledge/diagrams/CHG-0001/",
    ]
    arch = p["nodes"][4]
    assert arch["dependsOn"] == ["N02-requirements"]
    assert arch["inputs"] == ["docs/specs/CHG-0001/requirements.md"]
    assert arch["outputs"] == ["docs/architecture/", "docs/knowledge/diagrams/CHG-0001/"]
    assert arch["gates"] == ["critic-verdict"]
    assert p["nodes"][0]["gates"] == ["clarified"]
    assert p["nodes"][1]["gates"] == ["critic-verdict"]
    assert (p["nodes"][3]["gates"], p["nodes"][3]["dependsOn"]) == (["spec-freeze-approval"], ["N03-spec"])
    assert git(repo, "log", "-1", "--format=%s") == "chore(harness): plan CHG-0001 — Add account statements!"

    feature = json.loads(git(origin, "show", f"{STATE}:features/CHG-0001.json"))
    assert validate_schema("feature", feature).issues == []
    assert {k: feature[k] for k in ("changeId", "squad", "status", "footprint", "baseBranch")} == {
        "changeId": "CHG-0001",
        "squad": "default",
        "status": "analysis",
        "footprint": {},
        "baseBranch": "develop",
    }
    assert counter(origin) == "2"
    assert json.loads(read(repo, ".harness/changes/CHG-0001/feature.json")) == feature


def test_refuses_to_start_from_main_by_base_or_by_an_integration_branch_set_to_main(
    onboard: Callable[..., tuple[Path, Path]],
) -> None:
    repo, _ = onboard()
    with pytest.raises(RefusedError, match="never from main"):
        create(repo, base="main")
    with pytest.raises(RefusedError, match=r"integration branch or release/"):
        create(repo, base="feature/foo")
    put(repo, ".harness/config.yaml", read(repo, ".harness/config.yaml").replace("Branch: develop", "Branch: main"))
    git(repo, "commit", "-q", "-am", "chore: misconfigure")
    with pytest.raises(RefusedError, match="never from main"):
        create(repo)


def test_cuts_a_fix_from_a_release_branch_when_asked(onboard: Callable[..., tuple[Path, Path]]) -> None:
    repo, _ = onboard()
    git(repo, "switch", "-q", "-c", "release/1.2", "develop")
    git(repo, "push", "-q", "origin", "release/1.2")
    git(repo, "switch", "-q", "develop")
    create(repo, "Fix rounding", base="release/1.2")
    assert plan(repo, "CHG-0001")["baseBranch"] == "release/1.2"


def test_refuses_with_uncommitted_changes_to_tracked_files(onboard: Callable[..., tuple[Path, Path]]) -> None:
    repo, _ = onboard()
    put(repo, "README.md", "changed\n")
    with pytest.raises(RefusedError, match="uncommitted"):
        create(repo)


def test_brownfield_phase_0_b1_b7_in_order_with_the_sme_review_before_migration_nodes_then_1_2(
    onboard: Callable[..., tuple[Path, Path]],
) -> None:
    repo, _ = onboard()
    create(repo, "Modernise billing", mode="brownfield")
    p = plan(repo, "CHG-0001")
    assert validate_plan(p, agents=AGENTS).issues == []
    assert p["mode"] == "brownfield"
    assert phases(p) == ["0", "B1", "B2", "B2", "B3", "B4", "B5", "B5", "B5", "B6", "B6", "B7", "1", "2", "2", "2"]

    def by_phase(ph: str) -> list[Any]:
        return [n for n in p["nodes"] if n["phase"] == ph]

    # in brownfield the solution architecture follows the migration plan and reads the as-is bundle, and carries
    # citations as a node gate; the spec follows it
    arch = p["nodes"][-1]
    migration = next(n for n in by_phase("B6") if n.get("agent") == "migration-planner")
    assert (arch["agent"], arch["phase"]) == ("drawio-architect", "2")
    assert arch["id"] == f"N{len(p['nodes']):02d}-solution-arch"
    assert arch["dependsOn"] == [by_phase("1")[0]["id"], migration["id"]]
    assert arch["gates"] == ["critic-verdict", "citations"]
    assert "docs/knowledge/as-is/" in arch["inputs"]
    spec = next(n for n in p["nodes"] if n.get("agent") == "spec-author")
    assert spec["dependsOn"] == [by_phase("1")[0]["id"], migration["id"], arch["id"]]
    b4 = by_phase("B4")[0]
    assert (b4["kind"], b4["gates"], b4["approvers"]) == ("human-gate", ["sme-rule-confirmation"], ["@sme"])
    assert b4["id"] in migration["dependsOn"]
    assert next(n for n in by_phase("B6") if n["kind"] == "human-gate")["gates"] == ["sme-plan-approval"]
    assert {"citations", "critic-verdict"} <= set(by_phase("B1")[0]["gates"])
    okf = next(n for n in by_phase("B5") if n.get("agent") == "okf-documenter")
    assert {"docs-valid", "critic-verdict", "citations"} <= set(okf["gates"])
    assert {"characterisation-green", "critic-verdict"} <= set(by_phase("B7")[0]["gates"])


@pytest.mark.parametrize(
    ("template", "mode"), [("docs-only", "as-is"), ("migration", "migration"), ("upgrade", "upgrade")]
)
def test_template_sets_the_plan_mode(onboard: Callable[..., tuple[Path, Path]], template: str, mode: str) -> None:
    repo, _ = onboard()
    create(repo, "T", mode="brownfield", template=template)
    p = plan(repo, "CHG-0001")
    assert validate_plan(p, agents=AGENTS).issues == []
    assert (p["mode"], p["template"], p["specFreeze"]) == (mode, template, None)
    if template == "docs-only":
        assert phases(p) == ["B1", "B2", "B2", "B3", "B4", "B5", "B5", "B5"]
        assert not any("spec-freeze-approval" in n["gates"] for n in p["nodes"])
        assert [f"{n['phase']} {n.get('agent') or n['kind']}: {', '.join(n['outputs'])}" for n in p["nodes"]] == [
            "B1 repo-cartographer: .harness/re/inventory.json, .harness/re/history.json",
            "B2 repo-cartographer: .harness/re/graph.jsonl, .harness/re/modules/, .harness/re/system.json",
            "B2 dependency-analyst: .harness/re/deps/",
            "B3 rules-extractor: .harness/re/rules/",
            "B4 human-gate: ",
            "B5 drawio-architect: docs/knowledge/as-is/diagrams/",
            "B5 ui-reverse-engineer: .harness/re/ui/, docs/knowledge/as-is/screens/",
            "B5 okf-documenter: docs/knowledge/as-is/system/, docs/knowledge/as-is/components/, "
            "docs/knowledge/as-is/apis/, docs/knowledge/as-is/data/, docs/knowledge/as-is/decisions/, "
            "docs/knowledge/as-is/rules/, docs/knowledge/as-is/_meta/, .harness/re/coverage.json",
        ]
        ids = {n.get("agent"): n["id"] for n in p["nodes"]}
        okf = next(n for n in p["nodes"] if n.get("agent") == "okf-documenter")
        assert okf["dependsOn"] == [ids["drawio-architect"], ids["ui-reverse-engineer"]]
        outs = [(n["id"], o) for n in p["nodes"] for o in n["outputs"]]
        for a, x in outs:
            for b, y in outs:
                if a != b:
                    assert not (y.startswith(x) and x.endswith("/")), f"{a} {x} contains {b} {y}"
    else:
        # the freeze comes before the solution-arch node, which is numbered after it
        assert p["nodes"][-2]["gates"] == ["spec-freeze-approval"]
        assert (p["nodes"][-1]["agent"], p["nodes"][-1]["phase"]) == ("drawio-architect", "2")
        assert p["nodes"][-1]["gates"] == ["critic-verdict", "citations"]


def test_template_smoke_keeps_the_mode_value_and_has_a_freeze_its_later_phases_are_6_and_7(
    onboard: Callable[..., tuple[Path, Path]],
) -> None:
    repo, _ = onboard()
    r = create(repo, "Docs tweak", template="smoke")
    p = plan(repo, "CHG-0001")
    assert (p["mode"], p["template"]) == ("greenfield", "smoke")
    assert p["nodes"][-1]["gates"] == ["spec-freeze-approval"]
    assert r.later_phases == ["6", "7"]


def test_rejects_an_unknown_template_and_a_template_that_needs_brownfield_on_greenfield(
    onboard: Callable[..., tuple[Path, Path]],
) -> None:
    repo, _ = onboard()
    with pytest.raises(UsageError):
        create(repo, "T", template="nope")
    with pytest.raises(UsageError):
        create(repo, "T", template="docs-only")


def test_copies_the_regulated_profile_the_regulated_requester_is_github_actor_never_requested_by(
    onboard: Callable[..., tuple[Path, Path]], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _ = onboard(profile="regulated")
    with pytest.raises(UsageError, match="--requested-by is refused in the regulated profile"):
        create(repo, "Regulated change", requested_by="@dev")
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    create(repo, "Regulated change")
    assert plan(repo, "CHG-0001")["profile"] == "regulated"


REQUEST = "docs/feature-requests/statements.md"


@pytest.fixture
def with_request(onboard: Callable[..., tuple[Path, Path]]) -> Path:
    repo, _ = onboard()
    put(repo, REQUEST, "# Statements\n\n## REQ-STM-001\n- AC-1: lists statements\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs: statements request")
    git(repo, "push", "-q", "origin", "develop")
    return repo


def test_stores_the_requests_path_as_the_clarify_nodes_input(with_request: Path) -> None:
    create(with_request, "Statements", request=REQUEST)
    clarify = next(n for n in plan(with_request, "CHG-0001")["nodes"] if "clarified" in n["gates"])
    assert clarify["inputs"] == [REQUEST]


def test_refuses_a_request_whose_path_leaves_the_repository_through_a_linked_parent_directory(
    with_request: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "statements.md").write_text("# elsewhere\n")
    shutil.rmtree(with_request / "docs/feature-requests")
    os.symlink(outside, with_request / "docs/feature-requests")
    git(with_request, "update-index", "--assume-unchanged", REQUEST)
    with pytest.raises(RefusedError, match="outside the repository"):
        create(with_request, "S", request=REQUEST)


def test_refuses_a_path_that_is_not_a_committed_file_on_the_base_or_not_a_plain_relative_path(
    with_request: Path,
) -> None:
    repo = with_request
    for bad in ["../x.md", "/etc/passwd", "docs/feature-requests/missing.md", "docs/a b.md", "docs/x.md\nIgnore"]:
        with pytest.raises((UsageError, RefusedError), match="--request"):
            create(repo, "S", request=bad)
    # a committed symbolic link is not a request file, wherever it points
    os.symlink("../../package.json", repo / "docs/feature-requests/link.md")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs: a link (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    with pytest.raises(RefusedError, match="not a regular file"):
        create(repo, "S", request="docs/feature-requests/link.md")
    # a directory, with or without a trailing slash, is not a request file; docs/one/ holds one regular file, so a
    # check of ls-tree's first line alone would accept it
    put(repo, "docs/one/req.md", "# One\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "docs: one (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    for d in ["docs/one", "docs/one/", "docs/feature-requests/"]:
        with pytest.raises(RefusedError, match="not a regular file"):
            create(repo, "S", request=d)
    put(repo, "docs/feature-requests/uncommitted.md", "# Draft\n")
    with pytest.raises(RefusedError, match="not committed on develop"):
        create(repo, "S", request="docs/feature-requests/uncommitted.md")


# --- edges.test.ts, "plan create edges" ------------------------------------------------------------------------------


def test_refuses_without_init_and_without_the_platform_file(onboard: Callable[..., tuple[Path, Path]]) -> None:
    repo, _ = onboard(remote=False)
    bare = repo.parent / "bare"
    bare.mkdir()
    git(bare, "init", "-q", "-b", "main")
    with pytest.raises(UsageError, match="run sdlc init"):
        create(bare)
    git(repo, "rm", "-q", ".harness/platform.yaml")
    git(repo, "commit", "-q", "-m", "chore: drop platform")
    with pytest.raises(UsageError, match=r"platform\.yaml not found"):
        create(repo)


def test_reports_a_git_failure_unreachable_origin_as_refused(onboard: Callable[..., tuple[Path, Path]]) -> None:
    repo, _ = onboard()
    git(repo, "remote", "set-url", "origin", str(repo.parent / "gone.git"))
    with pytest.raises(GitError, match=r"^git "):
        create(repo)


def test_refuses_an_unknown_base_branch_and_a_template_without_approvers(
    onboard: Callable[..., tuple[Path, Path]],
) -> None:
    repo, _ = onboard(remote=False, owners={"productOwners": ["@o"], "techLeads": ["@o"]})
    with pytest.raises(UsageError):
        create(repo, base="release/9")
    with pytest.raises(UsageError, match="no approvers for sme-rule-confirmation"):
        create(repo, mode="brownfield")


# --- review.test.ts --------------------------------------------------------------------------------------------------


def test_checks_approvers_and_templates_before_allocating_an_id(onboard: Callable[..., tuple[Path, Path]]) -> None:
    repo, origin = onboard(owners=NO_SMES)
    with pytest.raises(UsageError):
        create(repo, mode="brownfield")
    with pytest.raises(UsageError):
        create(repo, template="greenfield")
    with pytest.raises(UsageError):
        create(repo, template="constructor")
    assert counter(origin) == "1"
    assert git(origin, "ls-tree", "--name-only", STATE, "features/") == "features/.gitkeep"
    assert git(repo, "branch", "--show-current") == "develop"


def test_refuses_an_invalid_squad_file_before_allocating(onboard: Callable[..., tuple[Path, Path]]) -> None:
    repo, origin = onboard()
    put(repo, ".harness/squads/default.yaml", "id: default\n")
    git(repo, "commit", "-q", "-am", "chore: break squad")
    with pytest.raises(UsageError, match=r"squads/default.yaml is invalid"):
        create(repo)
    assert counter(origin) == "1"


def test_rolls_back_when_the_branch_cannot_be_cut_record_abandoned_branch_removed_back_on_develop(
    onboard: Callable[..., tuple[Path, Path]],
) -> None:
    repo, origin = onboard()
    # On a side branch README.md is deleted but left behind untracked; develop tracks it, so cutting the feature
    # branch from develop would overwrite it and git refuses the switch.
    git(repo, "switch", "-q", "-c", "side")
    git(repo, "rm", "-q", "--cached", "README.md")
    git(repo, "commit", "-q", "-m", "chore: untrack readme")
    put(repo, "README.md", "untracked copy\n")
    with pytest.raises(GitError):
        create(repo, "Blocked")
    assert git(repo, "branch", "--list", "feature/*") == ""
    record = json.loads(git(origin, "show", f"{STATE}:features/CHG-0001.json"))
    assert record["status"] == "abandoned"
    assert not (repo / ".harness/changes/CHG-0001").exists()
    assert git(repo, "branch", "--show-current") == "side"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("integrationBranch: develop", "integrationBranch: --upload-pack=touch {marker}"),
        ("stateBranch: harness-state", "stateBranch: -x"),
        ("releaseBranchPrefix: release/", 'releaseBranchPrefix: ""'),
    ],
)
def test_refuses_hostile_refs_from_config(
    onboard: Callable[..., tuple[Path, Path]], tmp_path: Path, before: str, after: str
) -> None:
    repo, _ = onboard()
    marker = tmp_path / "pwned"
    put(repo, ".harness/config.yaml", read(repo, ".harness/config.yaml").replace(before, after.format(marker=marker)))
    git(repo, "commit", "-q", "-am", "chore: hostile config")
    with pytest.raises(UsageError, match=r"not a valid branch name|releaseBranchPrefix"):
        create(repo, base="release/1")
    assert not marker.exists()


def test_refuses_a_base_that_is_not_a_branch_name(onboard: Callable[..., tuple[Path, Path]]) -> None:
    repo, _ = onboard()
    with pytest.raises(UsageError, match="not a valid branch name"):
        create(repo, base="--orphan")


def test_cuts_from_the_up_to_date_base_even_when_another_clone_advanced_it(
    onboard: Callable[..., tuple[Path, Path]], clone_of: Callable[[Path], Path]
) -> None:
    repo, origin = onboard()
    other = clone_of(origin)
    git(other, "switch", "-q", "develop")
    git(other, "commit", "-q", "--allow-empty", "-m", "feat: newer develop")
    git(other, "push", "-q", "origin", "develop")
    create(repo, "Fresh")
    assert "feat: newer develop" in git(repo, "log", "--format=%s", "-3")


# --- solution-arch.test.ts, "the solution-arch node: when plan create adds it" (SDD 02 §13) ---------------------------

FOUR = ["N01-clarify", "N02-requirements", "N03-spec", "N04-spec-freeze"]


def ids(repo: Path, change: str = "CHG-0001") -> list[str]:
    return [n["id"] for n in plan(repo, change)["nodes"]]


def drop_line(repo: Path, file: str, line: str) -> None:
    text = read(repo, file)
    assert line in text
    put(repo, file, text.replace(line, ""))


def test_is_left_out_with_a_notice_when_sdlc_design_is_not_enabled_on_the_base(
    onboard: Callable[..., tuple[Path, Path | None]],
) -> None:
    # upstream's text-output half (`notice:` line) is the sdlc command's, PR 8
    repo, _ = onboard(remote=False)
    drop_line(repo, ".harness/config.yaml", "  - sdlc-design\n")
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: drop sdlc-design (fixture)")
    r = create(repo)
    assert ids(repo) == FOUR
    assert r.notice == (
        "this change has no solution architecture step (drawio-architect writes docs/architecture/solution.md before "
        "the spec): plugin sdlc-design is not enabled on develop: run sdlc init (it enables the plugins and squad "
        "roles this work needs) and merge what it writes through a reviewed PR"
    )


def test_is_left_out_with_a_notice_when_drawio_architect_is_not_in_the_squads_roster_on_the_base(
    onboard: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = onboard(remote=False)
    drop_line(repo, ".harness/squads/default.yaml", ", drawio-architect")
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: no architect (fixture)")
    r = create(repo)
    assert len(ids(repo)) == 4
    assert r.notice is not None
    assert "drawio-architect is not in squad default's roster on develop: run sdlc init (it enables" in r.notice


def test_is_decided_at_the_base_branchs_tip_not_in_the_checkout(
    onboard: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = onboard()
    # a local commit on develop drops the plugin; origin's develop (the base) still has it
    drop_line(repo, ".harness/config.yaml", "  - sdlc-design\n")
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: local only (fixture)")
    r = create(repo)
    assert ids(repo)[-1] == "N05-solution-arch"
    assert r.notice is None


def test_is_never_added_on_a_release_branch_nor_with_smoke_and_says_nothing_there(
    onboard: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = onboard(remote=False)
    git(repo, "branch", "release/1.0", "develop")
    fix = create(repo, "Fix", base="release/1.0")
    assert (ids(repo), fix.notice) == (FOUR, None)
    git(repo, "switch", "-q", "develop")
    smoke = create(repo, "S", template="smoke")
    assert (len(ids(repo, "CHG-0002")), smoke.notice) == (4, None)


def test_refuses_a_base_without_the_config_when_the_node_depends_on_it(
    onboard: Callable[..., tuple[Path, Path | None]],
) -> None:
    repo, _ = onboard(remote=False)
    git(repo, "branch", "-q", "bare", "main")
    text = read(repo, ".harness/config.yaml")
    put(repo, ".harness/config.yaml", text.replace("integrationBranch: develop", "integrationBranch: bare"))
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: point at a bare base (fixture)")
    with pytest.raises(RefusedError, match=r"\.harness/config\.yaml is not on bare: the plan's steps are decided"):
        create(repo)


def test_a_base_config_whose_profile_cannot_be_read_governs_the_bases_squad_as_regulated(
    onboard: Callable[..., tuple[Path, Path | None]],
) -> None:
    # upstream's loader at a commit: no profile given, the config there governs, and an unreadable one is regulated
    repo, _ = onboard()
    drop_line(repo, ".harness/config.yaml", "profile: lite\n")
    drop_line(repo, ".harness/platform.yaml", "profile: lite\n")
    squad = read(repo, ".harness/squads/default.yaml")
    jira_po = squad.replace('productOwners: ["@po"]', 'productOwners: ["jira:po"]')
    put(repo, ".harness/squads/default.yaml", jira_po)
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: a base without a profile (fixture)")
    git(repo, "push", "-q", "origin", "develop")
    # the checkout is valid lite again; the base is not
    text = read(repo, ".harness/config.yaml")
    put(repo, ".harness/config.yaml", text.replace("version: 1\n", "version: 1\nprofile: lite\n"))
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: local profile (fixture)")
    with pytest.raises(RefusedError, match=r"(?s)squads/default\.yaml on develop is invalid:.*regulated profile"):
        create(repo)


# --- plan-roster.test.ts and gates-rereview.test.ts, plan create's halves (SDD 10 §5) ---------------------------------


def test_regulated_plan_create_leaves_the_requester_out_of_the_spec_freeze(
    onboard: Callable[..., tuple[Path, Path | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # init --approvers specFreeze=@po+@dev,prApproval=@tl; plan validate's half is PR 2c's
    owners = {"productOwners": ["@po", "@dev"], "techLeads": ["@po", "@dev", "@tl"]}
    repo, _ = onboard(profile="regulated", owners=owners)
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    create(repo, "Roster")
    gate = next(n for n in plan(repo, "CHG-0001")["nodes"] if n["kind"] == "human-gate")
    assert "@po" in gate["approvers"] and "@dev" not in gate["approvers"]


def test_regulated_a_requester_who_is_the_only_owner_leaves_no_approver_and_plan_create_refuses(
    onboard: Callable[..., tuple[Path, Path | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, origin = onboard(profile="regulated", owners={"productOwners": ["@dev"], "techLeads": ["@dev"]})
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    with pytest.raises(UsageError, match="no approvers for spec-freeze-approval"):
        create(repo, "Alone")
    assert origin is not None and counter(origin) == "1"


def test_regulated_plan_create_refuses_jira_only_product_owners_when_the_checkouts_config_is_regulated(
    onboard: Callable[..., tuple[Path, Path | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, _ = onboard(profile="regulated", owners={**FULL, "productOwners": ["jira:acc-po"]})
    # regulated by the checkout's config alone: the platform file names no profile
    drop_line(repo, ".harness/platform.yaml", "profile: regulated\n")
    git(repo, *IDENTITY, "commit", "-q", "-am", "chore: no platform profile (fixture)")
    monkeypatch.setenv("GITHUB_ACTOR", "dev")
    with pytest.raises(UsageError, match=r"gateOwners\.productOwners: the regulated profile needs at least one"):
        create(repo, "Jira only")


def test_the_requester_is_a_github_login_with_its_at_compared_case_insensitively(
    onboard: Callable[..., tuple[Path, Path | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    # the "cannot approve" half is gate record's, PR 4
    repo, _ = onboard(profile="regulated", owners={**FULL, "techLeads": ["@po", "@tl"]})
    monkeypatch.setenv("GITHUB_ACTOR", "PO")
    create(repo, "X")
    assert json.loads(read(repo, ".harness/changes/CHG-0001/feature.json"))["requestedBy"] == "@PO"
    gate = next(n for n in plan(repo, "CHG-0001")["nodes"] if n["kind"] == "human-gate")
    assert "@po" not in gate["approvers"]
    # without GITHUB_ACTOR the requester is the git email, which the regulated profile refuses
    other, _ = onboard(profile="regulated")
    monkeypatch.delenv("GITHUB_ACTOR")
    with pytest.raises(UsageError, match="regulated profile needs the requester's GitHub login"):
        create(other, "Y")


# --- compensation after the switch (REQ-ORC-008; beyond upstream's cases) --------------------------------------------


def test_rolls_back_after_the_switch_when_writing_the_plan_fails(
    onboard: Callable[..., tuple[Path, Path | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, origin = onboard()

    def fail(path: Path, data: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("sdlc_state.plan_create._write_json", fail)
    with pytest.raises(OSError, match="disk full"):
        create(repo, "Blocked")
    assert git(repo, "branch", "--show-current") == "develop"
    assert git(repo, "branch", "--list", "feature/*") == ""
    assert not (repo / ".harness/changes/CHG-0001").exists()
    assert git(repo, "status", "--porcelain") == ""
    assert origin is not None
    assert json.loads(git(origin, "show", f"{STATE}:features/CHG-0001.json"))["status"] == "abandoned"


# --- plan-create.test.ts 452-512: the branching model a plan gets (PR 7a; the greenfield default, PR 8c) ---------

BROWNFIELD = [("brownfield", None), ("docs-only", "docs-only"), ("migration", "migration"), ("upgrade", "upgrade")]


@pytest.mark.parametrize(("kind", "template"), BROWNFIELD)
def test_a_brownfield_plan_has_no_branching_by_default(
    onboard: Callable[..., tuple[Path, Path]], kind: str, template: str | None
) -> None:
    repo, _ = onboard()
    create(repo, "T", mode="brownfield", template=template)
    p = plan(repo, "CHG-0001")
    assert "branching" not in p, kind
    # as the earlier model's template made it: the B1 node not moved to a worktree (three-level would)
    assert next(n for n in p["nodes"] if n["phase"] == "B1")["isolation"] == "none"


@pytest.mark.parametrize(("kind", "template"), BROWNFIELD)
def test_a_brownfield_plan_refuses_three_level_branching_with_the_how_to_writing_nothing(
    onboard: Callable[..., tuple[Path, Path]], kind: str, template: str | None
) -> None:
    repo, _ = onboard()
    before = git(repo, "rev-parse", "HEAD")
    with pytest.raises(UsageError) as err:
        create(repo, "T", mode="brownfield", template=template, branching="three-level")
    assert str(err.value) == (
        "branching three-level is not available for a brownfield change (mode brownfield, and the docs-only, "
        "migration and upgrade templates) yet: its rule and migration-plan reviews and the upgrade recipe run only "
        "with one change branch and PR; leave branching out and the change plans that way"
    ), kind
    assert git(repo, "branch", "--list", "feature/*") == ""
    assert git(repo, "rev-parse", "HEAD") == before
    assert git(repo, "branch", "--show-current") == "develop"


def test_a_greenfield_plan_is_three_level_when_asked_and_another_model_is_refused(
    onboard: Callable[..., tuple[Path, Path]],
) -> None:
    repo, _ = onboard()
    create(repo, "T", branching="three-level")
    assert plan(repo, "CHG-0001")["branching"] == "three-level"
    git(repo, "switch", "-q", "develop")
    with pytest.raises(UsageError) as err:
        create(repo, "U", branching="two-level")
    assert str(err.value) == (
        "branching takes three-level only, not 'two-level': leave it out and a greenfield change plans three-level, "
        "any other one change branch and PR"
    )
    assert git(repo, "branch", "--list", "feature/CHG-0002-*") == ""


# plan-create.test.ts:506 (M20e, carried D-48; owner 2026-12-18: the flip in PR 8): a greenfield plan is three-level
# with branching left out, the smoke template's too, its writer nodes on worktrees as three-level puts them
@pytest.mark.parametrize("template", [None, "smoke"])
def test_a_greenfield_plan_is_three_level_by_default(
    onboard: Callable[..., tuple[Path, Path]], template: str | None
) -> None:
    repo, _ = onboard()
    create(repo, "T", template=template)
    p = plan(repo, "CHG-0001")
    assert p["branching"] == "three-level"
    git(repo, "switch", "-q", "develop")
    create(repo, "U", template=template, branching="three-level")
    asked = plan(repo, "CHG-0002")
    assert [(n["id"], n.get("isolation")) for n in p["nodes"]] == [
        (n["id"], n.get("isolation")) for n in asked["nodes"]
    ]
    assert any(n.get("isolation") == "worktree" for n in p["nodes"])


# --- D-70: one trace per change ---------------------------------------------------------------------------------------


def test_a_new_plan_holds_a_random_trace_id_of_its_own(onboard: Callable[..., tuple[Path, Path]]) -> None:
    import re

    from sdlc_state.change_trace import derived_trace_id

    repo, _ = onboard()
    first = plan(repo, create(repo, "One").change_id)["trace"]
    git(repo, "switch", "-q", "develop")
    second = plan(repo, create(repo, "Two").change_id)["trace"]
    assert set(first) == {"traceId"} and re.fullmatch(r"[0-9a-f]{32}", first["traceId"])
    assert first["traceId"] != "0" * 32 and first != second
    assert first["traceId"] != derived_trace_id("CHG-0001")  # minted at random, not derived


def test_a_minted_trace_id_is_never_all_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    from sdlc_state import change_trace as trace

    drawn = iter(["0" * 32, "ab" * 16])
    monkeypatch.setattr("sdlc_state.change_trace.secrets.token_hex", lambda n: next(drawn))
    assert trace.mint_trace_id() == "ab" * 16
