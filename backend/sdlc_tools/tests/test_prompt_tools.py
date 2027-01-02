"""Prompts name only the typed tools that exist (D-73): every typed tool the command map names that `TOOLS` does not
build yet is absent from every agent prompt, the contract and every skill. A milestone that builds one takes it out
of the unbuilt set here without an edit, and rewrites the steps that need it."""

import re
from pathlib import Path

import pytest
from sdlc_core.load import parse_frontmatter
from sdlc_tools import TOOLS

ROOT = Path(__file__).resolve().parents[3]
DEFINITIONS = ROOT / "definitions"


def mapped_tools() -> set[str]:
    names: set[str] = set()
    for line in (ROOT / "docs/sdd/command-map.md").read_text(encoding="utf-8").splitlines():
        cells = line.split("|")
        if line.startswith("| `") and ("typed tool" in cells[2] or "P-06" in cells[2]):
            names |= set(re.findall(r"`([a-z_]+)\*?`", cells[3]))
    return names


UNBUILT = sorted(mapped_tools() - set(TOOLS))
_NAMES = "|".join(re.escape(n) if n.endswith("_") else re.escape(n) + r"\b" for n in UNBUILT)
NAMED = re.compile(rf"`(?:{_NAMES})[^`]*`")  # `mcp_*` is a family: any name it starts


def test_a_family_matches_any_name_it_starts_and_a_name_only_itself() -> None:
    assert NAMED.search("call `mcp_registry_list`") and NAMED.search("`pr_edit --title`")
    assert not NAMED.search("`pr_editor`") and not NAMED.search("`plan_status`")


def test_the_map_names_the_built_tools_and_some_not_yet_built() -> None:
    assert set(TOOLS) <= mapped_tools()
    assert {"record_verdict", "pr_edit", "node_complete", "mcp_"} <= set(UNBUILT)


@pytest.mark.parametrize(
    "path",
    sorted([*(DEFINITIONS / "agents").rglob("*.md"), *(DEFINITIONS / "skills").rglob("*.md")]),
    ids=lambda p: p.relative_to(ROOT).as_posix(),
)
def test_no_prompt_names_a_typed_tool_not_yet_built(path: Path) -> None:
    text = parse_frontmatter(path.read_text(encoding="utf-8"))[1]
    found = sorted({m.group(0) for m in NAMED.finditer(text)})
    assert not found, f"{path.relative_to(ROOT).as_posix()} names {found}"
