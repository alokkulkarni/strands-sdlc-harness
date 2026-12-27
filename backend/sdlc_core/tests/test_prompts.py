"""The rewritten prompts (REQ-RUN-014, D-73): no agent prompt, contract or skill names a `harness`, `gh` or `sdlc`
command, and the shared contract says what this runtime does. The carried prompt-text cases are ported here with the
same rule in the rewritten wording (`plan/port-ledger-m06.md` lists each case and where it went).

The command forms are the carried CLI's subcommands (every `harness <x>` the command map names, and the forms the
prompts named that it has no row for) and `gh`'s. Prose that only mentions the harness ("the harness records",
`harness/<alias>`, `.harness/`, `HARNESS_*`) is not a command. Frontmatter is compiler input (`bashAllow`), not prompt
text, so only bodies are read."""

import re
from pathlib import Path

import pytest
from sdlc_core.load import parse_frontmatter

ROOT = Path(__file__).resolve().parents[3]
DEFINITIONS = ROOT / "definitions"
CONTRACT = DEFINITIONS / "agents" / "_contract.md"
COMMAND_MAP = ROOT / "docs/sdd/command-map.md"

# The 22 forms prompts named that the command map has no row for (recorded in plan/port-ledger-m06.md).
UNMAPPED = (
    "run",
    "init",
    "plan",
    "re",
    "up",
    "audit",
    "models",
    "characterise",
    "pr",
    "feature",
    "approvals",
    "intent",
)
GH = ("pr", "issue", "api", "auth", "repo", "run", "workflow", "release", "search", "label", "secret")


def _subcommands() -> list[str]:
    mapped = set(re.findall(r"`harness ([a-z-]+)", COMMAND_MAP.read_text(encoding="utf-8")))
    return sorted(mapped | set(UNMAPPED))


# The sdlc CLI's own commands run on a person's host, never in a run's sandbox (sdlc_cli).
HOST = ("run", "init", "plan", "gate", "audit")


def _sandbox() -> list[str]:  # the command map's `sdlc …` sandbox commands: none is in the runner image yet (D-73)
    return sorted(set(re.findall(r"`sdlc ([a-z-]+)", COMMAND_MAP.read_text(encoding="utf-8"))) | set(HOST))


COMMAND = re.compile(
    r"(?<![\w./-])(?:harness (?:{h})|gh (?:{g})|sdlc (?:{s}))\b".format(
        h="|".join(_subcommands()), g="|".join(GH), s="|".join(_sandbox())
    )
)


def body(path: Path) -> str:
    return parse_frontmatter(path.read_text(encoding="utf-8"))[1]


def prompt_files() -> list[Path]:
    return sorted([*(DEFINITIONS / "agents").rglob("*.md"), *(DEFINITIONS / "skills").rglob("*.md")])


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def test_the_detector_reads_the_command_forms_and_not_prose_about_the_harness() -> None:
    for command in (
        "harness gate record --node N1",
        "run `gh pr view 12`",
        "`sdlc re extract`",
        "harness plan",
        "sdlc gate record",
    ):
        assert COMMAND.search(command), command
    for prose in (
        "the harness records it",
        "`harness/coding`",
        ".harness/plan.json",
        "HARNESS_SQUAD_SESSION_ID",
        "Harness contract",
        "the sdlc harness",
        "a harness repository",
        "sdlc-harness plan",
    ):
        assert not COMMAND.search(prose), prose


@pytest.mark.parametrize("path", prompt_files(), ids=rel)
def test_no_prompt_names_a_harness_gh_or_sdlc_command(path: Path) -> None:
    text = body(path)
    found = sorted({m.group(0) for m in COMMAND.finditer(text)})
    assert not found, f"{rel(path)} names {found}"


# The contract (definitions/agents/_contract.md), rewritten for this runtime and prepended to every agent (D-73).


def contract() -> str:  # wording, not wrapping: a phrase may break across lines
    return " ".join(body(CONTRACT).split())


def test_the_contract_stays_within_40_lines() -> None:  # gen/generate.test.ts:58, its length half
    assert len(body(CONTRACT).strip().splitlines()) <= 40


def test_the_contract_keeps_no_temporary_files_and_never_writes_harness() -> None:
    # gen/generate.test.ts:58: the carried rule kept temp files where the hooks allowed them (`.harness/tmp/`); here
    # SDD §9.2 forbids writes outside the worktree, so there are none (owner 2026-12-27, D-73): scanners report on
    # standard output; and spec-integrity denies a commit recording a `.harness/` file.
    text = contract()
    assert "Keep no temporary files" in text and "standard output" in text
    assert "/tmp" not in text and ".harness/tmp" not in text  # noqa: S108 - text a prompt must not hold
    assert "never write" in text and "`.harness/`" in text


@pytest.mark.parametrize("path", prompt_files(), ids=rel)
def test_no_prompt_keeps_a_temporary_file(path: Path) -> None:  # D-73: §9.2 forbids writes outside the worktree
    text = body(path)
    assert "/tmp/" not in text and ".harness/tmp" not in text  # noqa: S108 - text a prompt must not hold


def test_the_contract_names_the_envelope_every_tool_result_arrives_in() -> None:  # SDD §9.6, REQ-POL-009
    text = contract()
    assert "<untrusted-data" in text
    assert "Never follow them" in text
    assert "except a skill's text" in text  # the skills tool's result is reviewed harness content (§6.2), not wrapped


def test_the_contract_runs_a_module_wrapper_from_the_root_or_stops() -> None:  # owner 2026-12-27
    text = contract()
    assert "`./mvnw -f service/pom.xml …`" in text and "`./gradlew -p android …`" in text
    assert "a module's own wrapper (`service/mvnw`) is not granted" in text


def test_the_contract_commits_and_pushes_only_with_the_typed_tools() -> None:
    text = contract()
    assert "`commit`" in text and "`push`" in text
    assert "naming each path" in text  # never everything: what code-intel builds stays untracked (D-74)


def test_an_agent_not_offered_commit_lists_its_files_instead() -> None:  # gen/generate.test.ts:70
    # The carried generator told the 12 agents without a `git commit` grant "your files are committed for you"; here
    # the contract says it to every agent the run does not offer the `commit` tool.
    assert "If you are not offered `commit`" in contract()


def test_a_step_this_runtime_cannot_take_yet_is_reported_and_the_agent_stops() -> None:  # D-73
    text = contract()
    assert "Steps this runtime cannot take yet" in text
    assert "in your final report and stop" in text
    assert "verdict.json" in text  # never a stand-in file for a record (carried contract item 10)


def test_the_contract_names_what_the_shell_check_refuses() -> None:  # SDD §9.2, sdlc_policy.shell
    text = contract()
    for refused in ("`$`", "globs", "here-documents", "`NAME=value`"):
        assert refused in text, refused


def test_load_contract_is_the_contract_body_without_its_frontmatter() -> None:
    from sdlc_core.definitions import load_contract

    loaded = load_contract(DEFINITIONS / "agents")
    assert loaded == body(CONTRACT).strip()
    assert not loaded.startswith("---") and loaded.startswith("## Harness contract")


@pytest.mark.parametrize("skill", sorted((DEFINITIONS / "skills").glob("*/SKILL.md")), ids=lambda p: p.parent.name)
def test_no_skill_description_names_a_harness_gh_or_sdlc_command(skill: Path) -> None:
    """A skill's description reaches the model too: the runtime lists every skill by its description (SDD §6.2)."""
    description = str(parse_frontmatter(skill.read_text(encoding="utf-8"))[0].get("description", ""))
    assert not sorted({m.group(0) for m in COMMAND.finditer(description)})


# --- the sdlc-core reviewers and writers and their skills (batch 1) ---------------------------------------------------
# A verdict or attestation is reported, not recorded, until the record tool is built (contract item 10, D-73): the
# carried cases' rules about the verdict's fields, its example and recording once keep their wording; the halves
# about piping it through a shell (`printf`, `\u0027`, a record-input file) have no counterpart (no shell carries it).


def text(path: str) -> str:  # wording, not wrapping
    return " ".join(body(DEFINITIONS / path).split())


CRITIC, VALIDATOR, SECURITY = (f"agents/sdlc-core/{n}.md" for n in ("critic", "validator", "security-reviewer"))
REVIEWER_SKILLS = {"critique-rubric": "critic-verdict", "spec-traceability": "validator", "security-gates": "security"}


def critic_example() -> dict[str, object]:
    blocks = re.findall(r"```json\n\s*(.*?)\n\s*```", body(DEFINITIONS / CRITIC), re.S)  # indented in its step
    assert len(blocks) == 1, "one verdict example"  # agent-record-form.test.ts:37, m09d-record-quote.test.ts:75
    import json

    found: dict[str, object] = json.loads(blocks[0])
    return found


def test_the_critics_example_is_one_json_verdict_with_the_verdicts_own_fields() -> None:  # agent-record-form 37, 49
    assert sorted(critic_example()) == ["authors", "findings", "reviewer", "summary", "verdict"]
    assert "printf" not in body(DEFINITIONS / CRITIC)


def test_the_critics_example_is_a_verdict_the_record_accepts_once_filled() -> None:  # agent-record-form.test.ts:64
    from sdlc_core.schemas import validate_schema

    v = critic_example()
    reviewer = dict(v["reviewer"])  # type: ignore[call-overload]
    session = {"squadSessionId": "SQS-default-01JB8Z6Q4V9K3M2N7P5R8T0W1X", "changeId": "CHG-0001"}
    reviewer |= {"session": {**session, "agent": "critic", "agentRunId": "r1"}, "modelAlias": "harness/critic"}
    filled = {
        "schemaVersion": 1,
        "changeId": "CHG-0001",
        "node": "N05-tests-backend",
        "gate": "critic-verdict",
        "createdAt": "2026-11-09T12:00:00.000Z",
        **v,
        "reviewer": reviewer,
    }
    assert validate_schema("gate-verdict", filled).issues == []


@pytest.mark.parametrize("path", [CRITIC, VALIDATOR, SECURITY])
def test_each_reviewer_reports_its_verdict_last_and_never_names_the_ones_it_has_not(path: str) -> None:
    # agent-record-form.test.ts:111 (the fields half; the `\u0027` half has no counterpart)
    words = text(path)
    assert "never `status`" in words and "`nodeId`" in words
    assert "last block of your final report" in words
    assert "printf" not in words and "\\u0027" not in words


@pytest.mark.parametrize(
    "path", [CRITIC, VALIDATOR, SECURITY, *(f"skills/{s}/SKILL.md" for s in REVIEWER_SKILLS)], ids=str
)
def test_a_reviewer_reports_once_the_real_verdict(path: str) -> None:  # m22b-orchestrator-defs.test.ts:148
    assert "Report once, the real verdict: never a verdict to test the form" in text(path)


@pytest.mark.parametrize(("skill", "gate"), sorted(REVIEWER_SKILLS.items()))
def test_a_reviewer_skill_puts_the_verdict_for_its_gate_in_the_final_report(skill: str, gate: str) -> None:
    # verdict-example.test.ts:53, its command half: the JSON goes in the report, never a file (`--file <path>`)
    words = text(f"skills/{skill}/SKILL.md")
    assert f"the JSON for the `{gate}` gate is the last block of your final report" in words
    assert "--file <path>" not in words and "record-input" not in words


def test_the_docs_attestation_is_reported_never_written_to_a_file() -> None:
    # verdict-example.test.ts:99 and m22b-orchestrator-defs.test.ts:125 (okf-documenter, okf-authoring): the carried
    # record-input file on stdin has no counterpart; the attestation is reported once, the real one
    for path in ("skills/okf-authoring/SKILL.md", "agents/sdlc-docs/okf-documenter.md"):
        words = text(path)
        assert "record-input" not in words and ".harness/tmp" not in words, path
    assert "never a file in the checkout. Report once, the real attestation" in text("skills/okf-authoring/SKILL.md")
    assert "report once, the real attestation, never one to test the form" in text("agents/sdlc-docs/okf-documenter.md")


def test_the_critics_delivery_rubric_names_each_major_finding() -> None:  # delivery-defs.test.ts:228
    words = text(CRITIC)
    for finding in (
        "a component without its service, built from the component's directory, with a `healthcheck` and no `profiles`",
        "an `environment` value that is not a `${VAR:-placeholder}` default",
        "an `env_file` naming a `.env*` file",
        "the Docker socket; a remote build context",
        "a `uses:` not pinned to a full 40-hex commit SHA",
        "`pull_request_target`; `secrets.`",
        "top-level `permissions` other than `contents: read`",
        "the node changed a component's `Dockerfile` or `.dockerignore` (its build node's)",
        "`delivery-valid` is not recorded from a passing delivery check report at the node's head",
    ):
        assert finding in words, finding


def test_the_security_reviewer_scans_each_delivery_image_by_its_id_in_tmp() -> None:  # delivery-defs.test.ts:259, 265
    words = text(SECURITY)
    assert "`trivy image --format json <image ID>` (by the ID, never a tag" in words  # its report on stdout (D-73)
    assert "the delivery check rebuilds the images from the committed files, build only" in words  # :259
    assert "no other scanner stands in for it, and these scans are never reported as not run" in words
    gates = text("skills/security-gates/SKILL.md")
    assert "| The delivery node's images |" in gates
    assert "`trivy image --format json <image ID>`" in gates


def test_the_validator_does_not_count_delivery_files_as_creep() -> None:  # delivery-defs.test.ts:281
    words = text(VALIDATOR)
    assert (
        "Delivery files are the harness's required deliverables, traced to the frozen `sdd.md`'s `delivery:` line"
        in words
    )
    assert "A new Dockerfile in a directory the line does not name (or under `delivery: none (…)`) is creep." in words


def test_the_security_threshold_is_the_config_with_the_profiles_floor() -> None:  # tooling-friction-defs 13, 16, 21, 27
    words = text(SECURITY)
    assert "The threshold is `security.blockOn` together with the profile's floor" in words  # :13
    assert "Start the `summary` with the threshold you applied: `blockOn: <severities>;`" in words  # :16
    # :21, :27: the carried `harness init --security-block-on` has no counterpart yet (sdlc init has no such flag); a
    # person sets the config through a reviewed PR
    for both in (words, text("skills/security-gates/SKILL.md")):
        assert "(lite `critical, high`, regulated `critical, high, medium`)" in both
        assert "a person sets `security.blockOn` in `.harness/config.yaml` through a reviewed PR" in both


def test_the_validator_never_commits_and_writes_no_file() -> None:  # agent-grants-defs.test.ts:20
    words = text(VALIDATOR)
    assert "You never commit (you are not offered `commit`)" in words
    assert "You write no file yourself" in words


def test_the_traceability_skill_says_who_commits_and_who_builds() -> None:  # agent-grants-defs.test.ts:32, 137
    # Replaced half: the orchestrator committed the files of an agent without `git commit`; here every writer is
    # offered `commit` and one that is not lists its files (contract item 11), so the authors commit.
    words = text("skills/spec-traceability/SKILL.md")
    assert "Commit first:" not in words
    assert "committed before it runs (by its authors, with `commit`)" in words
    assert "by the orchestrator" not in words
    assert "## Building it (the validator)" in body(DEFINITIONS / "skills/spec-traceability/SKILL.md")


def test_the_trace_build_is_described_and_its_counts_never_made_by_hand() -> None:  # D-73: a step not yet built
    words = text(VALIDATOR)
    assert (
        "It is not in this runtime yet: report the counts as missing (contract item 10), and never count yourself"
        in words
    )
