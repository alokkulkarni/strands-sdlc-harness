"""A scratch repository as sdlc-harness `21adf8c`'s `harness init` and `landInit` leave it, for this folder's tests.

Upstream onboards with `harness init`; `sdlc init` is the last M04 PR, so `onboarded` writes the files init wrote
(`init_files`) and lands them on the integration branch.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from init_files import CONFIG, FULL, PLATFORM, SQUAD, owners_yaml
from sdlc_state.state import ensure_state_branch

STATE = "harness-state"
GIT = shutil.which("git") or "git"
IDENTITY = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]


def git(cwd: Path | str, *args: str) -> str:
    done = subprocess.run([GIT, *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def configure(repo: Path, name: str, email: str) -> None:
    git(repo, "config", "user.name", name)
    git(repo, "config", "user.email", email)
    git(repo, "config", "commit.gpgsign", "false")


def put(root: Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text)


def read(root: Path, path: str) -> str:
    return (root / path).read_text()


def onboarded(
    base: Path, *, remote: bool = True, profile: str = "lite", owners: dict[str, list[str]] | None = None
) -> tuple[Path, Path | None]:
    """A repository in `base` after `harness init` and its landing on develop; with `remote`, a bare origin too."""
    repo = base / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    configure(repo, "Test", "test@example.invalid")
    put(repo, "README.md", "# product\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: initial")
    origin = None
    if remote:
        origin = base / "origin.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(origin))
        git(repo, "remote", "add", "origin", str(origin))
        git(repo, "push", "-q", "-u", "origin", "main")
    git(repo, "switch", "-q", "-c", "develop")
    regulated = profile == "regulated"
    config = CONFIG.format(
        profile=profile,
        governance="  - sdlc-governance\n" if regulated else "",
        medium="    - medium\n" if regulated else "",
    )
    put(repo, ".harness/config.yaml", config)
    put(repo, ".harness/platform.yaml", PLATFORM.format(profile=profile))
    put(repo, ".harness/squads/default.yaml", SQUAD.format(owners=owners_yaml(owners or FULL)))
    ensure_state_branch(repo, STATE)
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: onboard sdlc-harness")
    if remote:
        git(repo, "push", "-q", "origin", "develop")
    return repo, origin
