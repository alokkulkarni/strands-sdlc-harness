"""Only `sdlc_state` writes `.harness/` (REQ-STA-003, SDD §5, D-39).

import-linter sees imports, not file writes, so this check reads the source: outside `sdlc_state`, no backend package
may hold a string that names `.harness`. Docstrings are exempt (schemas document the file they describe); everything
else that needs a `.harness/` path gets it from `sdlc_state`.
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


def harness_strings(source: str) -> list[int]:
    """Line numbers of string constants naming `.harness` that are not docstrings."""
    tree = ast.parse(source)
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
    return sorted(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and ".harness" in node.value
        and id(node) not in docstrings
    )


def violations(backend: Path) -> list[str]:
    found = []
    for path in sorted(backend.glob("sdlc_*/src/**/*.py")):
        if path.relative_to(backend).parts[0] == "sdlc_state":
            continue
        found += [f"{path.relative_to(backend)}:{line}" for line in harness_strings(path.read_text())]
    return found


def test_no_backend_package_but_sdlc_state_names_harness_paths() -> None:
    assert violations(BACKEND) == []


def test_the_check_finds_a_planted_write_and_exempts_docstrings(tmp_path: Path) -> None:
    mod = tmp_path / "sdlc_api" / "src" / "sdlc_api"
    mod.mkdir(parents=True)
    (mod / "ok.py").write_text('"""Reads `.harness/plan.json`."""\n\ndef f() -> None:\n    """`.harness/` too."""\n')
    (mod / "bad.py").write_text('from pathlib import Path\n\nPath(".harness/plan.json").write_text("{}")\n')
    own = tmp_path / "sdlc_state" / "src" / "sdlc_state"
    own.mkdir(parents=True)
    (own / "paths.py").write_text('PLAN = ".harness/plan.json"\n')
    assert violations(tmp_path) == ["sdlc_api/src/sdlc_api/bad.py:3"]
