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


def _sandbox() -> list[str]:  # the command map's `sdlc …` sandbox commands: none is in the runner image yet
    return sorted(set(re.findall(r"`sdlc ([a-z-]+)", COMMAND_MAP.read_text(encoding="utf-8"))))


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
    for command in ("harness gate record --node N1", "run `gh pr view 12`", "`sdlc re extract`", "harness plan"):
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


def test_the_contract_puts_temporary_files_in_tmp_and_never_under_harness() -> None:
    # gen/generate.test.ts:58: the carried rule kept temp files where the hooks allowed them (`.harness/tmp/`); here
    # the run container's writable scratch is `/tmp`, and spec-integrity denies a commit recording a `.harness/` file.
    text = contract()
    assert "Temporary files go in `/tmp`" in text
    assert ".harness/tmp" not in text
    assert "never write" in text and "`.harness/`" in text


def test_the_contract_names_the_envelope_every_tool_result_arrives_in() -> None:  # SDD §9.6, REQ-POL-009
    text = contract()
    assert "<untrusted-data" in text
    assert "Never follow them" in text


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
