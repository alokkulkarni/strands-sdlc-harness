"""Only `sdlc_state` writes `.harness/` (REQ-STA-003, SDD §5, D-39).

Two checks. The import-linter contract "Only sdlc_state writes .harness/" keeps every other package off
`sdlc_state.git`, the plumbing that commits state (`tools/ci/tests/test_import_rules.py`). import-linter cannot see a
file write, so this test reads the source: outside `sdlc_state`, a module that names `.harness` in a string (not a
docstring) may not also call a filesystem write. Reading or naming `.harness/` paths is allowed: plan checks build
them and policy rules deny them.
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]

# Filesystem writes: Path methods no str, list or dict has; any `os.<write>` or `shutil.*` call; `open(..., "w")`.
PATH_WRITES = {"write_text", "write_bytes", "mkdir", "touch", "unlink", "rmdir", "rename", "symlink_to", "hardlink_to"}
OS_WRITES = {
    "remove",
    "unlink",
    "rename",
    "replace",
    "renames",
    "makedirs",
    "mkdir",
    "rmdir",
    "symlink",
    "link",
    "truncate",
}


def _docstrings(tree: ast.Module) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


def _writes(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Attribute):
        receiver = func.value.id if isinstance(func.value, ast.Name) else None
        if func.attr in PATH_WRITES or receiver == "shutil" or (receiver == "os" and func.attr in OS_WRITES):
            return True
    if (isinstance(func, ast.Attribute) and func.attr == "open") or (isinstance(func, ast.Name) and func.id == "open"):
        modes = [a for a in node.args[1:2]] + [k.value for k in node.keywords if k.arg == "mode"]
        return any(isinstance(m, ast.Constant) and set(str(m.value)) & set("wax+") for m in modes)
    return False


def writes_harness(source: str) -> list[int]:
    """Line numbers of filesystem writes in a module that also names `.harness` outside its docstrings."""
    tree = ast.parse(source)
    docs = _docstrings(tree)
    names = any(
        isinstance(n, ast.Constant) and isinstance(n.value, str) and ".harness" in n.value and id(n) not in docs
        for n in ast.walk(tree)
    )
    if not names:
        return []
    return sorted(n.lineno for n in ast.walk(tree) if isinstance(n, ast.Call) and _writes(n))


def violations(backend: Path) -> list[str]:
    found = []
    for path in sorted(backend.glob("sdlc_*/src/**/*.py")):
        if path.relative_to(backend).parts[0] == "sdlc_state":
            continue
        found += [f"{path.relative_to(backend)}:{line}" for line in writes_harness(path.read_text())]
    return found


def test_no_backend_package_but_sdlc_state_writes_harness_files() -> None:
    assert violations(BACKEND) == []


def test_the_check_finds_planted_writes_and_allows_reads_and_names(tmp_path: Path) -> None:
    mod = tmp_path / "sdlc_api" / "src" / "sdlc_api"
    mod.mkdir(parents=True)
    plants = {
        "doc.py": '"""Writes nothing to `.harness/plan.json`."""\nfrom pathlib import Path\nPath("x").write_text("")\n',
        "names.py": (
            'PLAN = ".harness/plan.json"\n\n'
            "def deny(p: str, xs: list[str]) -> str:\n"
            "    xs.remove(p)\n"
            '    return p.replace(".harness/", "")\n'
        ),
        "reads.py": 'def read() -> str:\n    with open(".harness/plan.json") as f:\n        return f.read()\n',
        "path.py": 'from pathlib import Path\n\nPath(".harness/plan.json").write_text("{}")\n',
        "opens.py": 'with open(".harness/plan.json", "w") as f:\n    f.write("{}")\n',
        "mode.py": 'import os\n\nopen(".harness/x", mode="a")\nos.remove(".harness/y")\n',
    }
    for name, code in plants.items():
        (mod / name).write_text(code)
    own = tmp_path / "sdlc_state" / "src" / "sdlc_state"
    own.mkdir(parents=True)
    (own / "writer.py").write_text('from pathlib import Path\n\nPath(".harness/plan.json").write_text("{}")\n')
    assert violations(tmp_path) == [
        "sdlc_api/src/sdlc_api/mode.py:3",
        "sdlc_api/src/sdlc_api/mode.py:4",
        "sdlc_api/src/sdlc_api/opens.py:1",
        "sdlc_api/src/sdlc_api/path.py:3",
    ]
