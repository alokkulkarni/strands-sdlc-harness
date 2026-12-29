"""The release manager, the delivery engineers, QA and their skills, rewritten for this runtime (REQ-RUN-014, D-73,
batch 3). The carried prompt-text cases that read these files are ported here in the rewritten wording; each cites
its upstream `file:line` (sdlc-harness 21adf8c, `packages/cli/test/` or `packages/generator/test/`).

The delivery node's check and every container step need the delivery sandbox (P-06), which this runtime does not
have (no Docker socket in the run sandbox), so they are described and reported as not run (contract item 10). An
attestation is reported as the last block of the final report until the record tool is built; the halves of a case
about passing it through a shell (a record-input file under `.harness/tmp`, `printf`) have no counterpart. The worker
writes each commit's `Harness-Node` line and the `commit` tool refuses a message holding one, so the prompts leave it
out of the message."""

import json
import re

import pytest
from sdlc_core.load import parse_frontmatter
from test_prompts import DEFINITIONS, body, text

RELEASE = "agents/sdlc-release/release-manager.md"
UPGRADE = "agents/sdlc-modernise/upgrade-engineer.md"
QA = tuple(f"agents/sdlc-quality/{n}.md" for n in ("backend-qa", "web-qa", "mobile-qa"))
ENGINEERS = (
    ("agents/sdlc-backend/java-engineer.md", "skills/stack-java-spring/SKILL.md"),
    ("agents/sdlc-backend/dotnet-engineer.md", "skills/stack-dotnet/SKILL.md"),
    ("agents/sdlc-web/react-engineer.md", "skills/stack-react/SKILL.md"),
)
CODERS = (
    *(agent for agent, _ in ENGINEERS),
    *(f"agents/sdlc-mobile/{n}-engineer.md" for n in ("flutter", "kotlin", "react-native", "swift")),
)
STACKS = tuple(
    f"skills/stack-{n}/SKILL.md"
    for n in ("java-spring", "dotnet", "react", "flutter", "kotlin-android", "react-native", "swift")
)
NO_PROBE = re.compile(r"never (?:one|a verdict|an attestation) to test the form")


def front(path: str) -> dict[str, object]:
    found: dict[str, object] = parse_frontmatter((DEFINITIONS / path).read_text(encoding="utf-8"))[0]
    return found


def allow(path: str) -> list[str]:
    return [str(e) for e in front(path).get("bashAllow") or []]  # type: ignore[attr-defined]


# --- the stack engineers' component image (delivery-defs.test.ts) -----------------------------------------------------


@pytest.mark.parametrize(("agent", "skill"), ENGINEERS, ids=lambda p: p.split("/")[-2])
def test_each_stack_engineer_writes_its_components_dockerfile(agent: str, skill: str) -> None:
    # delivery-defs.test.ts:27 [java-engineer, dotnet-engineer, react-engineer]; the delivery check is described, not
    # named, and is not in this runtime yet (the delivery sandbox)
    words = text(agent)
    assert "## The component's image" in body(DEFINITIONS / agent)
    for phrase in (
        "When the frozen `sdd.md`'s `delivery:` line names your module's directory, your node owns the module's "
        "`Dockerfile` and `.dockerignore`",
        "a pinned base image in every stage: an exact version tag or a digest, never `latest`",
        "a multi-stage build: ",
        "a non-root `USER` in the final stage",
        "a `HEALTHCHECK` whose command exits 0 once the app answers",
        "may count its 401 as up",
        "You have no `docker` command",
        "the delivery node's check builds and starts the image (in the delivery sandbox, which this runtime does not "
        "have yet)",
        "the person reopens your node with the report's cause",
        "When the line says `none (<reason>)` or does not name your directory, write no Dockerfile",
        "A Dockerfile elsewhere that a Compose service at the base builds with your module's directory as its "
        "context is yours too",
        "one already in your directory you keep working (when the change has a delivery node, its check builds every "
        "Dockerfile)",
    ):
        assert phrase in words, phrase
    assert re.search(
        r"a `\.dockerignore` that leaves out `\.env\*`, `\.harness/` and the build output.*"
        r"\(a module at the repository root also `docs/`\)",
        words,
    )
    assert any("Dockerfile and .dockerignore" in str(o) for o in front(agent)["outputs"])  # type: ignore[attr-defined]
    assert not any(re.match(r"docker\b", e) for e in allow(agent))
    # the stack skill shows a pinned, multi-stage, non-root image with a health check
    raw = body(DEFINITIONS / skill)
    assert "## Container image" in raw
    assert re.search(r"```dockerfile\nFROM \S+:\d\S* AS build\n", raw)
    assert "\nHEALTHCHECK " in raw
    assert not re.search(r"FROM \S+:latest", raw)
    assert "leaves out `.env*`, `.harness/`" in text(skill)


def test_the_upgrade_engineer_moves_the_components_base_image() -> None:  # delivery-defs.test.ts:69
    words = text(UPGRADE)
    assert "## The component's image" in body(DEFINITIONS / UPGRADE)
    for phrase in (
        "As an upgrade's Java or .NET build node, your node owns the component's `Dockerfile` and `.dockerignore`",
        "Move every stage's base image to the target runtime",
        "pinned to an exact version tag or a digest, never `latest`",
        "keep the multi-stage build, the non-root `USER`, `EXPOSE` and the `HEALTHCHECK` working",
        "leaves out `.env*`, `.harness/` and the build output",
        "You have no `docker` command",
        "when the line says `none (<reason>)` and the base has no Dockerfile there, write none",
        "(in the delivery sandbox, which this runtime does not have yet)",
    ):
        assert phrase in words, phrase
    assert not any(re.match(r"docker\b", e) for e in allow(UPGRADE))


def test_the_stack_skills_examples_are_non_root_and_name_the_project() -> None:  # delivery-defs.test.ts:89
    assert "\nUSER 101\n" in body(DEFINITIONS / "skills/stack-react/SKILL.md")
    assert "RUN dotnet publish Accounts.Api.csproj -c Release" in body(DEFINITIONS / "skills/stack-dotnet/SKILL.md")


# --- release-manager: the delivery node (delivery-defs.test.ts) -------------------------------------------------------


def test_the_release_manager_produces_delivery_valid_without_raw_docker() -> None:
    # delivery-defs.test.ts:101 (frontmatter: compiler input, unchanged; the two harness grants compile to the
    # delivery sandbox and the record tool, test_compile.py)
    fm = front(RELEASE)
    assert {"harness delivery verify", "harness gate record"} <= set(allow(RELEASE))
    assert not any(re.match(r"docker\b", e) for e in allow(RELEASE))
    assert fm["gates"] == {"produces": ["delivery-valid"], "mustPass": []}
    assert "brownfield" in fm["modes"]  # type: ignore[operator]
    assert "implementation-plan" in fm["skills"]  # type: ignore[operator]


def test_the_release_manager_writes_compose_with_health_checks_and_placeholders() -> None:  # delivery-defs:110
    words = text(RELEASE)
    assert "### The delivery node (phase 5)" in body(DEFINITIONS / RELEASE)
    for phrase in (
        "one service per component, built from its directory (`build: { context: api }`), each with a `healthcheck` "
        "and no `profiles`",
        "values only as `${VAR:-placeholder}` defaults, never a secret",
        "never from `.env` or `.env.example`",
        "goes under a Compose profile",
        "no Docker socket",
    ):
        assert phrase in words, phrase


def test_a_health_check_that_counts_a_401_as_up_is_said_under_risks() -> None:  # delivery-defs.test.ts:120
    words = text(RELEASE)
    assert "A health check is healthy when its command exits 0" in words
    assert "may count its 401 as up" in words
    assert (
        "it proves the service answers, not that anyone can sign in, so say so in your plan file (under Risks), where "
        "the critic reads it, and in your report" in words
    )
    assert re.search(r"`test: \[\"CMD-SHELL\", \"curl [^`]*grep -qxE '200\|401'\"\]`", words)


def test_the_release_manager_writes_a_read_only_sha_pinned_ci_workflow() -> None:  # delivery-defs.test.ts:129
    # The `git ls-remote` sentence is the carried one: the policy denies it to the release manager, so the step ends
    # in "report that and stop" (left for the owner, rewrite rule 6).
    words = text(RELEASE)
    for phrase in (
        "`on: pull_request` with `branches` the integration branch and `release/*` only; top-level "
        "`permissions: contents: read`",
        "every `uses:` pinned to a full 40-hex commit SHA",
        "Never write a SHA from memory: resolve each with `git ls-remote https://github.com/<owner>/<action> "
        "refs/tags/<tag> 'refs/tags/<tag>^{}'`",
        "when it cannot be resolved, report that and stop",
        "no `secrets.` and no `pull_request_target`",
        "one job per component running its stack's build, tests and lint",
        "none when the repository uses another CI system",
    ):
        assert phrase in words, phrase


def test_the_release_manager_keeps_the_delivery_files_already_there_working() -> None:  # delivery-defs.test.ts:143
    assert (
        "Read the delivery files already there first (Dockerfiles, Compose files, workflows) and keep them working"
        in text(RELEASE)
    )


def attestation() -> dict[str, object]:
    blocks = re.findall(r"```json\n\s*(.*?)\n\s*```", body(DEFINITIONS / RELEASE), re.S)
    assert len(blocks) == 1, "one attestation example"
    found: dict[str, object] = json.loads(blocks[0])
    return found


def test_the_delivery_check_is_described_and_reported_as_not_run() -> None:
    # delivery-defs.test.ts:148, in the rewritten wording: `harness delivery verify` becomes the delivery check, which
    # needs the delivery sandbox this runtime does not have; the attestation is reported, never a file on stdin
    words = text(RELEASE)
    for phrase in (
        "The delivery check then builds every image",
        "The check is not in this runtime yet (the delivery sandbox): say in your final report that it did not run "
        "(contract item 10)",
        "You have no `docker` command",
        "that is its build node's to fix, never yours. Stop and report the component",
        "You never change a component's `Dockerfile` or `.dockerignore`",
        "No other linter stands in for it, and there is no skip",
        "GitHub Actions must run in the repository",
        "the last block of your final report (contract item 10)",
        "report once, the real attestation, never one to test the form",
        "The record refuses it unless the report passed at the node's head",
        "While the check cannot run here, report no attestation: there is no passing report",
    ):
        assert phrase in words, phrase
    assert "trivy" not in words  # the delivery check runs no scanner (review round 1 upstream)
    assert "record-input" not in words and "Write tool" not in words


def test_the_delivery_attestation_is_one_json_the_record_accepts_once_filled() -> None:  # delivery-defs.test.ts:148
    from sdlc_core.schemas import validate_schema

    a = attestation()
    assert a["reviewer"] == {"kind": "tool", "id": "release-manager"}  # `reviewer.id` is the agent, never the tool
    assert sorted(a) == ["findings", "reviewer", "summary", "verdict"]
    session = {"squadSessionId": "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X", "changeId": "CHG-0001"}
    reviewer = dict(a["reviewer"])
    reviewer |= {
        "session": {**session, "agent": "release-manager", "agentRunId": "r1"},
        "modelAlias": "harness/release",
    }
    filled = {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": "N09-delivery",
        "gate": "delivery-valid",
        "createdAt": "2026-11-09T12:00:00.000Z",
        **a,
        "reviewer": reviewer,
    }
    assert validate_schema("gate-verdict", filled).issues == []


def test_the_release_manager_keeps_its_phase_7_duties() -> None:
    # delivery-defs.test.ts:165 (a command case): replaced; `harness gate verify --release <version>` becomes the
    # release check (release verify), described and not in this runtime yet
    raw, words = body(DEFINITIONS / RELEASE), text(RELEASE)
    assert "### Deploys and releases" in raw
    assert "The release check (release verify) checks it" in words
    assert "Opening the PR and the release check are not in this runtime yet" in words


# --- the release skills and the release PR (release-plugin.test.ts) ---------------------------------------------------


def test_the_release_train_assembles_and_records_and_never_cuts() -> None:  # release-plugin.test.ts:25
    words = text("skills/release-train/SKILL.md")
    assert "stub" not in words.lower()
    assert "the workflow runs the release assembly" in words
    assert "The release record keeps the version each repository was cut at" in words
    assert "It never cuts" in words
    assert "not in this runtime yet" in words


def test_the_release_workflow_skills_hold_its_rules() -> None:  # release-plugin.test.ts:33
    release = text("skills/gh-actions-release/SKILL.md")
    assert "release-<version>" in release and "contents: write" in release
    assert "The prod job's first step after its checkout runs the release check for `prod-release-approval`" in release
    aws = text("skills/aws-oidc-deploy/SKILL.md")
    assert "role-to-assume" in aws and "no static" in aws.lower()


def test_the_release_pr_holds_the_accepted_divergences_and_the_release_check() -> None:  # release-plugin.test.ts:43
    words = text(RELEASE)
    assert "accepted divergences" in words
    assert "The release check (release verify) checks it" in words
    assert front(RELEASE)["gates"] == {"produces": ["delivery-valid"], "mustPass": []}


# --- the writers' attestations (m22b-orchestrator-defs.test.ts:125) ---------------------------------------------------


@pytest.mark.parametrize("path", [*QA, RELEASE], ids=lambda p: p.split("/")[-1])
def test_a_writer_reports_its_attestation_once_never_through_a_file(path: str) -> None:
    # m22b-orchestrator-defs.test.ts:125 [backend-qa, web-qa, mobile-qa, release-manager]: the record-input file on
    # stdin (`< .harness/tmp/<id>-record-input.json`, written "with your Write tool") has no counterpart; the
    # never-a-probe half and the no-`printf` half are ported
    words = text(path)
    assert NO_PROBE.search(words)
    assert "record-input" not in words and "printf" not in words


@pytest.mark.parametrize("path", QA, ids=lambda p: p.split("/")[-1])
def test_a_qa_agent_reports_the_red_first_attestation_last(path: str) -> None:  # D-73, contract item 10
    words = text(path)
    assert "Report the attestation for the `tests-red-first` gate on your own node" in words
    assert "is the last block of your final report (contract item 10" in words
    assert "attaching it as evidence is not in this runtime yet" in words


# --- code-intel for the modernisation agents (generate.test.ts:316) ---------------------------------------------------


def test_the_upgrade_engineer_takes_evidence_from_code_intel() -> None:  # generate.test.ts:316 [upgrade-engineer]
    assert "code-intel" in front(UPGRADE)["mcp"]  # type: ignore[operator]
    raw = body(DEFINITIONS / UPGRADE)
    assert "`code-intel`" in raw and "`cite`" in raw
    assert re.search(r"not approved|not granted|not on you", raw)


# --- this runtime's commit, evidence and recipe steps (D-73) ----------------------------------------------------------


UPGRADE_SKILLS = tuple(f"skills/{n}/SKILL.md" for n in ("dotnet-upgrade", "frontend-codemods", "mobile-ui-testing"))


@pytest.mark.parametrize("path", [*CODERS, *QA, UPGRADE, RELEASE, "skills/tdd-loop/SKILL.md", *UPGRADE_SKILLS], ids=str)
def test_the_worker_writes_the_node_line_so_a_message_leaves_it_out(path: str) -> None:
    # the commit tool refuses a message holding `Harness-Node:` and the worker appends it (sdlc_worker.workspace)
    words = text(path)
    assert "leave it out of" in words or "the worker adds" in words, path
    for carried in ("as its last paragraph", "with the trailer", "with the node's trailer", "→ <to>`, with the node's"):
        assert carried not in words, carried


@pytest.mark.parametrize("path", CODERS, ids=str)
def test_a_coder_fills_its_plan_file_before_any_commit(path: str) -> None:  # SDD 02 §13; `plan md`, `plan complete`
    words = text(path)
    assert "Before any commit in your node — yours or your QA agent's — fill your plan file" in words
    assert "completing the node checks both (SDD 02 §13)" in words


@pytest.mark.parametrize(
    "path", [*STACKS, "skills/playwright-e2e/SKILL.md", "skills/mobile-ui-testing/SKILL.md"], ids=str
)
def test_a_stack_skill_names_its_reports_and_attaches_nothing(path: str) -> None:  # evidence attach, not built
    words = text(path)
    assert "is not in this runtime yet: name them in your final report (contract item 10)" in words
    assert "--kind test-report" not in words


def test_tdd_loop_commits_with_the_commit_tool_and_attaches_nothing() -> None:
    words = text("skills/tdd-loop/SKILL.md")
    assert "Commit with the `commit` tool, naming each path you wrote" in words
    assert "Attaching is not in this runtime yet: name each report file in your final report" in words
    assert "git commit" not in words and "--replaces" not in words


@pytest.mark.parametrize("path", [UPGRADE, "skills/openrewrite-recipes/SKILL.md"], ids=str)
def test_the_upgrade_recipe_is_reported_and_never_run_by_hand(path: str) -> None:
    # `harness upgrade recipe` (the command map's `sdlc upgrade recipe`) is in no runner image yet; `mvn` could run
    # the plugin, so the prompt says never to
    words = text(path)
    assert "The recipe run is not in this runtime yet" in words
    assert "never run OpenRewrite yourself" in words


def test_no_upgrade_skill_keeps_its_log_in_a_file_outside_the_tree() -> None:  # SDD §9.2: no temporary files
    words = text("skills/dotnet-upgrade/SKILL.md")
    assert "outside the source tree" not in words
    assert "prints its log on standard output" in words


@pytest.mark.parametrize(
    ("path", "refused"),
    [
        ("skills/playwright-e2e/SKILL.md", "PLAYWRIGHT_JUNIT_OUTPUT_NAME="),  # a `NAME=value` prefix
        ("skills/stack-react-native/SKILL.md", "in `android/`"),  # `cd`: the directory flag instead
        ("skills/stack-react-native/SKILL.md", "#"),  # a shell comment in a command line
        ("skills/stack-swift/SKILL.md", "#"),
    ],
)
def test_no_command_form_the_shell_check_refuses(path: str, refused: str) -> None:  # contract item 12
    commands = re.findall(r"```bash\n(.*?)```", body(DEFINITIONS / path), re.S)
    assert all(refused not in block for block in commands)
    if refused != "#":
        assert refused not in body(DEFINITIONS / path)


@pytest.mark.parametrize(
    ("path", "flag"),
    [
        ("skills/stack-java-spring/SKILL.md", "`./mvnw -f service/pom.xml …`"),
        ("skills/stack-react/SKILL.md", "`pnpm -C web test`"),
        ("skills/stack-react-native/SKILL.md", "`./gradlew -p android assembleDebug`"),
    ],
)
def test_a_stack_skill_runs_a_modules_build_from_the_root(path: str, flag: str) -> None:  # owner 2026-12-27
    assert flag in text(path)
