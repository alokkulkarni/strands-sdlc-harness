"""Coverage per Python package (CLAUDE.md rule 9, carried QA): each package needs at least 85% of its lines and,
separately, of its branches; a package with nothing to measure passes. Reads coverage.py's JSON report.

Usage: python3 tools/ci/coverage_gate.py coverage.json
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

MINIMUM = 85.0
ROOT = Path(__file__).resolve().parents[2]


def packages(root: Path) -> dict[str, str]:
    """Package name → path prefix (relative to root) for every workspace package and the CI tools."""
    found = {src.name: f"{src.relative_to(root).as_posix()}/" for src in sorted(root.glob("backend/sdlc_*/src/sdlc_*"))}
    return found | {"tools.ci": "tools/ci/"}


def _percent(covered: int, total: int) -> float | None:
    return None if total == 0 else 100.0 * covered / total


def shortfalls(
    report: Mapping[str, Any], prefixes: Mapping[str, str], root: Path = ROOT, minimum: float = MINIMUM
) -> list[str]:
    totals = {name: [0, 0, 0, 0] for name in prefixes}  # statements, covered lines, branches, covered branches
    problems: list[str] = []
    for path, data in report["files"].items():
        relative = Path(path).relative_to(root).as_posix() if Path(path).is_absolute() else path
        name = next((n for n, prefix in prefixes.items() if relative.startswith(prefix)), None)
        if name is None:
            problems.append(f"{relative} is measured but belongs to no gated package")
            continue
        s = data["summary"]
        for i, key in enumerate(("num_statements", "covered_lines", "num_branches", "covered_branches")):
            totals[name][i] += s[key]
    for name, (statements, lines, branches, covered) in totals.items():
        for kind, percent in (("lines", _percent(lines, statements)), ("branches", _percent(covered, branches))):
            if percent is not None and percent < minimum:
                problems.append(f"{name}: {kind} {percent:.1f}% < {minimum:.0f}%")
    return problems


def main(argv: Sequence[str], root: Path = ROOT) -> int:
    report = json.loads(Path(argv[0]).read_text())
    problems = shortfalls(report, packages(root), root)
    for problem in problems:
        print(problem)
    print("coverage per package: " + ("below the minimum" if problems else "every package at or above the minimum"))
    return 1 if problems else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
