"""Coverage per Python package (CLAUDE.md rule 9, carried QA): at least 85% of lines and of branches, each package
on its own, so a well-tested package cannot hide a weak one. A package with nothing to measure passes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tools.ci.coverage_gate import main, packages, shortfalls

ROOT = Path(__file__).resolve().parents[3]


def summary(statements: int, lines: int, branches: int = 0, covered_branches: int = 0) -> dict[str, Any]:
    return {
        "summary": {
            "num_statements": statements,
            "covered_lines": lines,
            "num_branches": branches,
            "covered_branches": covered_branches,
        }
    }


PACKAGES = {"sdlc_core": "backend/sdlc_core/src/sdlc_core/", "tools.ci": "tools/ci/"}


def test_every_workspace_package_and_the_ci_tools_are_gated() -> None:
    found = packages(ROOT)
    expected = {"sdlc_core", "sdlc_state", "sdlc_policy", "sdlc_runtime", "sdlc_tools", "sdlc_worker", "sdlc_api"}
    assert expected | {"sdlc_cli", "tools.ci"} == set(found)
    assert found["sdlc_core"] == "backend/sdlc_core/src/sdlc_core/"


def test_packages_at_or_above_the_minimum_pass() -> None:
    files = {"backend/sdlc_core/src/sdlc_core/a.py": summary(20, 17, 4, 4), "tools/ci/b.py": summary(10, 10, 2, 2)}
    assert shortfalls({"files": files}, PACKAGES) == []


def test_a_weak_package_fails_even_when_the_total_passes() -> None:
    files = {"backend/sdlc_core/src/sdlc_core/a.py": summary(10, 5), "tools/ci/b.py": summary(990, 990)}
    found = shortfalls({"files": files}, PACKAGES)
    assert len(found) == 1 and "sdlc_core" in found[0] and "lines" in found[0]


def test_branches_are_gated_apart_from_lines() -> None:
    files = {"tools/ci/b.py": summary(100, 100, 10, 8)}
    found = shortfalls({"files": files}, PACKAGES)
    assert len(found) == 1 and "branches" in found[0] and "80.0%" in found[0]


def test_a_package_split_over_files_is_summed() -> None:
    files = {"tools/ci/a.py": summary(10, 10), "tools/ci/b.py": summary(10, 7)}
    assert shortfalls({"files": files}, PACKAGES) == []  # 17 of 20 lines


def test_a_package_with_nothing_to_measure_passes() -> None:
    assert shortfalls({"files": {"tools/ci/__init__.py": summary(0, 0)}}, PACKAGES) == []


def test_a_measured_file_outside_every_package_fails() -> None:
    found = shortfalls({"files": {"backend/stray.py": summary(1, 1)}}, PACKAGES)
    assert found == ["backend/stray.py is measured but belongs to no gated package"]


def test_absolute_paths_are_read_relative_to_the_root(tmp_path: Path) -> None:
    files = {str(tmp_path / "tools/ci/b.py"): summary(10, 1)}
    assert len(shortfalls({"files": files}, PACKAGES, root=tmp_path)) == 1


def test_main_exits_one_on_a_shortfall_and_zero_otherwise(tmp_path: Path, capsys: Any) -> None:
    report = tmp_path / "coverage.json"
    report.write_text(json.dumps({"files": {"tools/ci/b.py": summary(10, 1)}}))
    assert main([str(report)], root=ROOT) == 1
    assert "tools.ci" in capsys.readouterr().out
    report.write_text(json.dumps({"files": {"tools/ci/b.py": summary(10, 10)}}))
    assert main([str(report)], root=ROOT) == 0
