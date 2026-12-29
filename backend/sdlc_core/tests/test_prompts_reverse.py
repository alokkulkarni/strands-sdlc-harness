"""Batch 4 of the prompt rewrite (REQ-RUN-014, D-73): the reverse-engineering, modernisation, design and platform
agents and their skills name no `harness`, `gh` or `sdlc` command. The carried prompt-text cases that read them are
ported here in the rewritten wording (`plan/port-ledger-m06.md` lists each case and where it went).

None of the reverse-engineering builds (`sdlc re …`, `sdlc characterise …`, `sdlc docs …`) is in the runner image, so
each step that ran one is described by what it does and reported as not run (contract item 10), and its files are
never written by hand. The code-intel tools are named as the model is offered them (`code-intel_<tool>`, SDD §6.8);
while they are not on an agent it reads the cited lines with `read`."""

import pytest
from test_prompts import DEFINITIONS, body, text

DRAWIO_ARCHITECT = "agents/sdlc-design/drawio-architect.md"
MCP_ENGINEER = "agents/sdlc-platform/mcp-engineer.md"
CHARACTERISATION_TESTER = "agents/sdlc-modernise/characterisation-tester.md"
RE_AGENTS = [
    "agents/sdlc-reverse/repo-cartographer.md",
    "agents/sdlc-reverse/dependency-analyst.md",
    "agents/sdlc-reverse/rules-extractor.md",
    "agents/sdlc-reverse/ui-reverse-engineer.md",
    CHARACTERISATION_TESTER,
]


def skill(name: str) -> str:
    return text(f"skills/{name}/SKILL.md")


# --- agent-grants-defs.test.ts ----------------------------------------------------------------------------------------


def test_the_drawio_architect_never_deletes_and_returns_a_stray_path() -> None:  # agent-grants-defs.test.ts:78
    # The Copilot cloud agent's half has no counterpart: that path was dropped (owner 2026-12-18).
    words = text(DRAWIO_ARCHITECT)
    assert "You have no `rm` or `git rm`: never delete or empty a file" in words
    assert "return its path as to remove in your final report, never naming it in a `commit`" in words
    assert "Copilot" not in words


def test_the_drawio_architect_commits_with_the_typed_tool_when_it_is_offered() -> None:  # contract item 11
    words = text(DRAWIO_ARCHITECT)
    assert "commit them with `commit`, naming each path, when you are offered it" in words
    assert "the orchestrator commits them" not in words


def test_the_drawio_export_skill_says_who_commits_the_exports() -> None:  # agent-grants-defs.test.ts:90
    words = skill("drawio-export")
    assert "- Commit the `.drawio`, both exports and the manifest together." not in words
    assert "The `.drawio` and both exports go in one commit: yours with `commit` when you are offered it" in words
    assert "`git commit`" not in words


def test_migration_strategy_commits_the_plan_before_the_review() -> None:  # agent-grants-defs.test.ts:112
    # Replaced half: "otherwise by the orchestrator" becomes contract item 11's "list them in your final report".
    words = skill("migration-strategy")
    assert "commit both before the review" not in words
    assert "both are committed before the review (with `commit`; if you are not offered it, list them" in words
    assert "by the orchestrator" not in words
    assert "`git commit`" not in words


def test_code_graph_queries_reads_the_json_the_builds_wrote() -> None:  # agent-grants-defs.test.ts:122
    words = skill("code-graph-queries")
    assert "they are not in this runtime yet (contract item 10): read the JSON they wrote there" in words
    assert "never write it yourself" in words


def test_the_dependency_commands_are_the_dependency_analysts() -> None:  # agent-grants-defs.test.ts:127
    words = skill("dependency-levels")
    assert (
        "These commands are dependency-analyst's; repo-cartographer reads what they wrote under `.harness/re/deps/`"
        in words
    )


def test_a_modules_dependency_tool_takes_its_directory_flag_after_the_goal() -> None:
    # `./mvnw dependency:tree … -f service/pom.xml` and `./gradlew dependencies … -p android` decided Allow for
    # dependency-analyst; `-p android dependencies` (the flag first) is denied, and `cd` is denied (contract item 12).
    assert "its directory flag goes after the goal too (`-f <module>/pom.xml`, `-p <module>`), never `cd`" in skill(
        "dependency-levels"
    )


def test_strangler_decomposition_reads_a_citation_span() -> None:  # agent-grants-defs.test.ts:132
    assert "citation spans (`path:Lstart-Lend`, read with `read`)" in skill("strangler-decomposition")


def test_the_mcp_engineer_reports_the_red_report_and_the_pr() -> None:  # agent-grants-defs.test.ts:165
    # The attach and `gh pr create` become contract item 10 steps; `cd <server> && npm test` is denied (no `cd`), so the
    # npm scripts take the server's directory after the script name (`npm test --prefix <server>`, decided Allow).
    words = text(MCP_ENGINEER)
    assert "Attaching the red run's JUnit report to the evidence is not in this runtime yet" in words
    assert "Opening the registry and access-policy PR" in words and "is not in this runtime yet" in words
    assert "(`npm test --prefix <server>`), never `cd <server>` or `npm --prefix <server> test`" in words
    assert "copy it to `governance/mcp-tools/<id>.json` with `read` and `write`, never `cp`" in words


def test_the_mcp_skills_name_the_forms_it_can_run() -> None:  # agent-grants-defs.test.ts:178
    assert "Copy it into the server's repository with `read` and `write`" in skill("mcp-server-authoring")
    assert (
        "`npm run snapshot --prefix <server> > <server>/tools.snapshot.json` from the worktree root, copy it to "
        "`governance/mcp-tools/<id>.json` in the registry's checkout with `read` and `write`, and hash that file with "
        "`node`"
    ) in skill("mcp-registry-entry")


# --- m22b-orchestrator-defs.test.ts:125 (characterisation-tester, mcp-engineer) ---------------------------------------
# The record-input file on stdin has no counterpart (nothing passes through a shell); the attestation is reported once.


@pytest.mark.parametrize(
    ("path", "gates"),
    [(CHARACTERISATION_TESTER, ["characterisation-green", "equivalence"]), (MCP_ENGINEER, ["tests-red-first"])],
)
def test_a_writers_attestation_is_reported_never_written_to_a_file(path: str, gates: list[str]) -> None:
    words = text(path)
    assert "record-input" not in words and "printf" not in words
    assert "report once, the real attestation, never one to test the form" in words
    for gate in gates:
        assert f"Report the attestation for the `{gate}` gate" in words, gate
    assert "last block of your final report" in words


# --- generate.test.ts:316: the reverse-engineering and modernisation agents take evidence from code-intel -------------


@pytest.mark.parametrize("path", RE_AGENTS)
def test_each_re_agent_names_code_intel_its_cite_and_what_to_do_without_it(path: str) -> None:
    words = text(path)
    assert "`code-intel`" in words
    assert "`code-intel_cite`" in words  # the tool as the model is offered it (SDD §6.8)
    assert "not on you" in words
    assert "with `read`" in words  # the fallback: the cited lines read, never a command


@pytest.mark.parametrize("path", RE_AGENTS)
def test_no_re_agent_names_a_code_intel_tool_without_its_server(path: str) -> None:
    for bare in ("`cite`", "`callers`", "`data_access`", "`search_symbols`", "`endpoints`"):
        assert bare not in text(path), bare


# --- governance-plugin.test.ts:28 (model-risk) and platform-plugin.test.ts:48, 65 ------------------------------------


def test_model_risk_keeps_review_dates_and_the_regulated_author_check() -> None:  # governance-plugin.test.ts:28
    # `--pr <n>` was a flag of the platform team's host command; the rule it carries is kept in prose.
    words = skill("model-risk")
    assert "`reviewBy`" in words
    assert "given the PR's number, reads the author from GitHub and refuses it" in words


def test_the_platform_skills_carry_the_lint_rules() -> None:  # platform-plugin.test.ts:48
    authoring = skill("mcp-server-authoring")
    assert 'No generic "execute" tools' in authoring
    assert "untrusted(source, data)" in authoring
    review = skill("mcp-security-review")
    assert "The tool-description lint runs on the server's snapshot" in review  # `harness mcp lint`
    assert "not in this runtime yet" in review
    entry = skill("mcp-registry-entry")
    assert "Never set `status: approved`" in entry
    assert "No grant wider than the request" in entry


def test_the_mcp_engineer_names_the_lint_and_the_templates_place() -> None:  # platform-plugin.test.ts:65
    words = text(MCP_ENGINEER)
    assert "tool-description lint" in words
    assert "templates/mcp-server-ts" in words


# --- D-73: steps whose tool is not built are described and reported, never done by hand -------------------------------


def test_the_reverse_engineering_builds_are_reported_never_written_by_hand() -> None:
    cartographer = text(RE_AGENTS[0])
    assert "never write `inventory.json` or `history.json` yourself" in cartographer
    assert "The graph is the worker's" in cartographer and "Never write `graph.jsonl` yourself" in cartographer
    assert "never write `candidates.json` yourself" in text("agents/sdlc-reverse/rules-extractor.md")
    deps = text("agents/sdlc-reverse/dependency-analyst.md")
    assert "never write its files yourself" in deps
    assert "never a clean result" in deps


def test_the_characterisation_evidence_run_is_not_stood_in_for_by_mvn() -> None:
    for words in (text(CHARACTERISATION_TESTER), skill("characterisation-testing")):
        assert "`mvn -f tests/characterisation/pom.xml test -Dcharacterisation.adapter=legacy`" in words  # Allow
        assert "never stamp reports into `evidence/` yourself" in words


def test_the_drawio_architect_exports_with_the_drawio_cli_and_reports_the_lint() -> None:
    # `xvfb-run drawio …` (decided Allow for drawio-architect, without `-a`); the lint, the export manifest and the
    # stale check are the diagram export's, not in this runtime yet.
    words = skill("drawio-export")
    assert (
        "`xvfb-run drawio --no-sandbox --disable-gpu --disable-dev-shm-usage --export --format png --scale 2 "
        "--border 20 --output docs/architecture/png/<name>.png docs/architecture/drawio/<name>.drawio`"
    ) in words
    assert "--format pdf --crop --border 20" in words
    assert "never write `diagram-exports.json` yourself" in words
    assert "DRAWIO" not in words and "settings.local.json" not in words
    architect = text(DRAWIO_ARCHITECT)
    assert "The diagram lint" in architect and "is not in this runtime yet" in architect
    assert "never render a PDF with other tools" in architect


def test_the_citation_check_reads_the_cited_lines_and_reports_the_verdict() -> None:
    words = skill("citation-check")
    assert "Read the exact cited lines with `read`" in words
    assert "the record takes them from the worker's records" in words
    assert "last block of your final report (contract item 10)" in words
    assert "report it as missing (never count it yourself)" in words  # the node's total is the sample build's count


def test_no_skill_in_this_batch_keeps_a_bash_block_of_harness_commands() -> None:
    for name in ("okf-graph", "drawio-c4", "drawio-export", "solution-architecture", "characterisation-testing"):
        assert "```bash" not in body(DEFINITIONS / "skills" / name / "SKILL.md"), name
