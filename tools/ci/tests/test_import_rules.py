"""M02 exit: the import rules fail a planted violation (SDD §5, CLAUDE.md rule 14, D-39).

Each case copies the backend packages into a temporary folder, plants one import and runs ``lint-imports`` against
that copy with the repository's own contract, so the real tree is never touched.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PACKAGES = sorted(p.name for p in (ROOT / "backend").iterdir() if (p / "src").is_dir())


def lint_imports(tmp_path: Path, plant: dict[str, str]) -> subprocess.CompletedProcess[str]:
    src = tmp_path / "src"
    for name in PACKAGES:
        shutil.copytree(ROOT / "backend" / name / "src" / name, src / name)
    for relative, code in plant.items():
        (src / relative).write_text(code)
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    env = {**os.environ, "PYTHONPATH": str(src)}  # the copy shadows the installed workspace packages
    lint = Path(sys.executable).with_name("lint-imports")
    return subprocess.run(
        [str(lint), "--config", str(tmp_path / "pyproject.toml")], cwd=tmp_path, env=env, capture_output=True, text=True
    )


def test_the_eight_packages_are_checked() -> None:
    assert PACKAGES == [
        "sdlc_api", "sdlc_cli", "sdlc_core", "sdlc_policy", "sdlc_runtime", "sdlc_state", "sdlc_tools", "sdlc_worker",
    ]  # fmt: skip


def test_the_clean_tree_keeps_the_contract(tmp_path: Path) -> None:
    result = lint_imports(tmp_path, {})
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("package", [p for p in PACKAGES if p != "sdlc_runtime"])
@pytest.mark.parametrize("statement", ["import strands", "from strands.agent import Agent", "import strands_harness"])
def test_strands_outside_sdlc_runtime_is_refused(tmp_path: Path, package: str, statement: str) -> None:
    result = lint_imports(tmp_path, {f"{package}/planted.py": statement + "\n"})
    assert result.returncode != 0, result.stdout
    assert "Only sdlc_runtime imports strands BROKEN" in result.stdout


def test_strands_inside_sdlc_runtime_is_allowed(tmp_path: Path) -> None:
    result = lint_imports(tmp_path, {"sdlc_runtime/planted.py": "import strands\nimport strands_harness\n"})
    assert result.returncode == 0, result.stdout + result.stderr


def test_an_indirect_import_through_sdlc_runtime_is_allowed(tmp_path: Path) -> None:
    # The rule is about who imports strands, not who uses sdlc_runtime (the worker builds agents through it).
    plant = {"sdlc_runtime/planted.py": "import strands\n", "sdlc_worker/planted.py": "import sdlc_runtime.planted\n"}
    result = lint_imports(tmp_path, plant)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("package", [p for p in PACKAGES if p != "sdlc_state"])
@pytest.mark.parametrize("statement", ["import sdlc_state.git", "from sdlc_state.git import commit_files"])
def test_the_state_plumbing_outside_sdlc_state_is_refused(tmp_path: Path, package: str, statement: str) -> None:
    # D-39: only sdlc_state writes .harness/; its git plumbing (commit_files and the rest) is its own.
    result = lint_imports(tmp_path, {f"{package}/planted.py": statement + "\n"})
    assert result.returncode != 0, result.stdout
    assert "Only sdlc_state writes .harness/ BROKEN" in result.stdout


def test_the_state_library_itself_is_open_to_every_package(tmp_path: Path) -> None:
    plant = {"sdlc_cli/planted.py": "from sdlc_state.state import allocate_change_id\n"}
    result = lint_imports(tmp_path, plant)
    assert result.returncode == 0, result.stdout + result.stderr
