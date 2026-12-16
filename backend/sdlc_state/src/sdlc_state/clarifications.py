"""The clarifications reader (carried SDD 02 §5, skill clarify-requirements; REQ-ORC-001, REQ-GOV-006).

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` (`readClarifications`, `withoutFences`, and the
`clarified` branch of `attestationProblems`). `.harness/changes/<id>/clarifications.md` passes when every `## Q<n>.`
section has a non-empty `**Answer:**` or `**Waived:**` line anywhere in its section (subheadings included). A question
heading at another level or in another style is reported with the format to use, never skipped; fenced code blocks are
not read. `clarified_problems` is the `clarified` gate's re-check, which gate record runs before it writes a passing
verdict and gate verify (PR 5) on every committed one; the open questions are what gate verify's note counts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from sdlc_state.plan_dag import CHANGES
from sdlc_state.repo_files import NotRegularError, read_regular

# a clarifications file is kilobytes: far past any a person writes
MAX_CLARIFICATIONS_BYTES = 1024 * 1024
CLARIFY_FORMAT = (
    'write "## Q1. <question>" then "**Answer:** …" or "**Waived:** <who> — <why>" (skill clarify-requirements)'
)
_MARKERS = ("```", "~~~")
_CLOSE_TAIL = re.compile(r"[ \t]*\r?")
_SECTION = re.compile(r"^## ", re.MULTILINE)
_QUESTION = re.compile(r"Q[0-9]+\.")
_LOOKS_LIKE = re.compile(r"Q[0-9]+")
_ANSWERED = re.compile(r"^\*\*(Answer|Waived):\*\*[ \t]*\S", re.MULTILINE)
_OTHER_LEVEL = re.compile(r"^(#|#{3,6})[ \t]+(Q[0-9]+(?![A-Za-z0-9_]).*)$", re.MULTILINE)


@dataclass(frozen=True)
class Clarifications:
    problems: list[str]
    # the questions neither answered nor waived, `Q<n>` each
    open: list[str]


def _without_fences(raw: str) -> str:
    """The text without its closed fenced blocks: a line starting with ``` or ~~~ opens one, the next line that is that
    marker alone (trailing blanks and a CRLF line's carriage return allowed) closes it, and both go with what is
    between; a fence never closed is read as text. One backward pass finds each line's next closing line per marker,
    one forward pass drops the blocks: linear in the text."""
    lines = raw.split("\n")
    count = len(lines)
    closing = [[-1] * (count + 1) for _ in _MARKERS]
    for i in range(count - 1, -1, -1):
        for k, marker in enumerate(_MARKERS):
            line = lines[i]
            closes = line.startswith(marker) and _CLOSE_TAIL.fullmatch(line[3:]) is not None
            closing[k][i] = i if closes else closing[k][i + 1]
    kept: list[str] = []
    i = 0
    while i < count:
        line = lines[i]
        k = next((k for k, marker in enumerate(_MARKERS) if line.startswith(marker)), -1)
        close = closing[k][i + 1] if k >= 0 and i + 1 < count else -1
        if close < 0:
            kept.append(line)
            i += 1
        else:
            kept.append("")
            i = close + 1
    return "\n".join(kept)


def read_clarifications(raw: str) -> Clarifications:
    """The problems of a clarifications file's text and its open questions (fenced code is never read)."""
    text = _without_fences(raw)
    problems: list[str] = []
    open_ids: list[str] = []
    questions = 0
    for section in _SECTION.split(text)[1:]:
        heading = section.split("\n")[0].strip()
        if _QUESTION.match(heading):
            questions += 1
            if not _ANSWERED.search(section):
                ident = heading.split(".")[0][:12]  # the file is anyone's text: an id is Q and digits, cut short
                open_ids.append(ident)
                problems.append(f"clarifications.md: {ident} is neither answered nor waived")
        elif _LOOKS_LIKE.match(heading):
            problems.append(f'clarifications.md: "## {heading}" is not in the ## Q<n>. format: {CLARIFY_FORMAT}')
    for m in _OTHER_LEVEL.finditer(text):
        problems.append(
            f'clarifications.md: "{m.group(1)} {m.group(2).strip()}" is not in the ## Q<n>. format: {CLARIFY_FORMAT}'
        )
    if questions == 0 and not problems:
        problems.append("clarifications.md has no questions (## Q1. …)")
    return Clarifications(problems, open_ids)


def clarified_problems(root: Path | str, change_id: str, node_id: str) -> list[str]:
    """The `clarified` gate's re-check of `node_id` (an attestation, carried SDD 02 §5): the change's clarifications
    file is there and passes `read_clarifications`. Each problem reads `<node>.clarified: …`. A file that is a symbolic
    link, in a linked folder, not a regular file, over its size or not UTF-8 is a problem, never read through."""
    label = f"{node_id}.clarified"
    root = Path(root)
    try:
        data = read_regular(root / CHANGES / change_id / "clarifications.md", MAX_CLARIFICATIONS_BYTES, root=root)
    except FileNotFoundError:
        return [f"{label}: clarifications.md is missing"]
    except NotRegularError:
        return [f"{label}: clarifications.md is a symbolic link or not a regular file: it is not read"]
    except OSError as err:
        return [f"{label}: clarifications.md cannot be read ({err.strerror or err})"]
    if data is None:
        return [f"{label}: clarifications.md is over {MAX_CLARIFICATIONS_BYTES} bytes: it is not read"]
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError:
        return [f"{label}: clarifications.md is not UTF-8 text"]
    return [f"{label}: {p}" for p in read_clarifications(raw).problems]
