"""The squad session (carried D-27; carried SDD 02 §5, "Identity and separation of duties"; REQ-GOV-006):
`SQS-<squad>-<ULID>`.

Ported from sdlc-harness `21adf8c` `packages/cli/src/gates.ts` (`ulid`, `squadSession`) and `worktree.ts`
(`linkedMain`, `sessionsRoot`). A run exports its session as HARNESS_SQUAD_SESSION_ID; without one, the first call
mints an ID and caches it in the main checkout's `.harness/tmp/sessions/current`, and every later call (in any work tree
of the checkout) reuses it.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path

from sdlc_state.errors import UsageError
from sdlc_state.git import GitError, git
from sdlc_state.repo_files import no_link

CACHE = ".harness/tmp/sessions/current"
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_SQS = re.compile(r"SQS-[a-z][a-z0-9-]*-[0-9A-HJKMNP-TV-Z]{26}")
# how often a call without hard links looks for the cache another first call is creating (5 ms apart)
_WAITS = 20


def ulid(now: int | None = None) -> str:
    """A ULID: 48-bit time in milliseconds (`now`, else the clock) and 80 random bits, in Crockford base32."""
    t = int(time.time() * 1000) if now is None else now
    stamp = ""
    for _ in range(10):
        stamp = _CROCKFORD[t % 32] + stamp
        t //= 32
    return stamp + "".join(_CROCKFORD[b % 32] for b in secrets.token_bytes(16))


def linked_main(root: Path | str) -> Path | None:
    """The main worktree of a linked worktree at `root`, else None: linked only when git's own directory is not its
    common one (a submodule or a separate git directory is no linked worktree), the main worktree being the first of
    `git worktree list` (none when it is bare)."""
    try:
        own = git(root, ["rev-parse", "--path-format=absolute", "--git-dir"])
        common = git(root, ["rev-parse", "--path-format=absolute", "--git-common-dir"])
        if Path(own).resolve() == Path(common).resolve():
            return None
        fields = git(root, ["worktree", "list", "--porcelain", "-z"]).split("\0\0")[0].split("\0")
    except (GitError, OSError):
        return None
    path = fields[0][len("worktree ") :] if fields[0].startswith("worktree ") else ""
    return Path(path) if path and "bare" not in fields else None


def sessions_root(root: Path | str) -> Path:
    """Where a checkout keeps its sessions (`.harness/tmp/sessions/`): its main worktree's when linked."""
    return linked_main(root) or Path(root)


def squad_session(root: Path | str, squad: str) -> str:
    """The squad session: HARNESS_SQUAD_SESSION_ID when set (a malformed value is refused); otherwise this squad's ID
    cached in the main checkout's `.harness/tmp/sessions/current`; otherwise a new `SQS-<squad>-<ULID>`, cached."""
    env = os.environ.get("HARNESS_SQUAD_SESSION_ID")
    if env:
        if not _SQS.fullmatch(env):
            raise UsageError(
                f"HARNESS_SQUAD_SESSION_ID {json.dumps(env, ensure_ascii=False)} is not SQS-<squad>-<ULID>"
            )
        return env
    top = sessions_root(root)
    no_link(top, CACHE, "the session cache")  # a committed link is never read through, nor written through
    cache = top / CACHE

    def cached() -> str | None:
        try:
            found = cache.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return None
        return found if _SQS.fullmatch(found) and found.startswith(f"SQS-{squad}-") else None

    hit = cached()
    if hit:
        return hit
    # Concurrent first calls must agree: the ID is written whole to a temporary file and linked into place; one link
    # wins. Always link first: a check for the cache before it would race with another first call.
    minted = f"SQS-{squad}-{ulid()}"
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(f"{cache.name}.{os.getpid()}.{ulid()}")
    tmp.write_text(f"{minted}\n", encoding="utf-8")
    try:
        try:
            os.link(tmp, cache)
            return minted
        except FileExistsError:
            pass
        except OSError:
            # a filesystem without hard links (FAT, some network mounts): create it exclusively
            try:
                fd = os.open(cache, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            except FileExistsError:
                for _ in range(_WAITS):
                    if cached():
                        break
                    time.sleep(0.005)
            else:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    out.write(f"{minted}\n")
                return minted
        won = cached()
        if won:
            return won
        os.replace(tmp, cache)  # another squad's, or broken: replace it whole
        return minted
    finally:
        tmp.unlink(missing_ok=True)
