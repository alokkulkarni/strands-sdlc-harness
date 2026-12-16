"""The build nodes a commit message names (carried owner decisions 13a and 52; carried D-32; REQ-ORC-004, REQ-ORC-005).

Ported from sdlc-harness `21adf8c` `packages/cli/src/node-trailer.ts`. Every `Harness-Node: <id>` line, wherever it is
in the message, read one line at a time: not git's trailer parser, which reads only the last paragraph, where Claude
Code puts its `Co-Authored-By:` paragraph. `plan complete` and the TDD-order check read commits with it, so they cannot
disagree.
"""

from __future__ import annotations

import re

_LINE = re.compile(r"Harness-Node:[ \t]*(\S+)[ \t]*")
_SHA = re.compile(r"[0-9a-f]{40,64}")


def nodes_named(message: str) -> list[str]:
    """The distinct node IDs the message's `Harness-Node:` lines name, in order (linear in the number of IDs)."""
    out: dict[str, None] = {}
    for line in message.split("\n"):
        m = _LINE.fullmatch(line.removesuffix("\r"))
        if m:
            out[m[1]] = None
    return list(out)


def messages_of(log: str) -> dict[str, str]:
    """Each commit's full message, by `git log -z --format=%H%n%B` output (NUL between commits)."""
    out: dict[str, str] = {}
    for entry in log.split("\0"):
        at = entry.find("\n")
        sha = (entry if at < 0 else entry[:at]).strip()
        if _SHA.fullmatch(sha):
            out[sha] = "" if at < 0 else entry[at + 1 :]
    return out
