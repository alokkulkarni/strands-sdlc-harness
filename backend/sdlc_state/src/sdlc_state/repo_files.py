"""The one reader and the write check of the repository's own files (CLAUDE.md rules 19 and 21).

A committed file is data: a symbolic link in its place, or in any folder between the root and it, never sends a read or
a write outside the repository, a FIFO or a device is never read, and no read goes past its limit. Only the folders
under the root are checked, never those above it (a checkout may itself sit behind a link). sdlc-harness `21adf8c`
follows links: this is stricter (a departure, in `plan/port-ledger-m04.md`).
"""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Sequence
from pathlib import Path

from sdlc_state.errors import RefusedError

NOT_REGULAR = "is a symbolic link or not a regular file"
# what a state document (a plan, a verdict, a register, a record) may hold: far past any the harness writes
MAX_FILE_BYTES = 16 * 1024 * 1024


class NotRegularError(OSError):
    """A path that is a symbolic link, or a FIFO, device, directory or socket, or is reached through a linked folder:
    never read through."""


def _first_link(root: Path, parts: Sequence[str]) -> Path | None:
    at = root
    for part in parts:
        at = at / part
        if at.is_symlink():
            return at
    return None


def linked_folder(root: Path, path: Path) -> Path | None:
    """The first folder between `root` and `path` that is a symbolic link, or None."""
    return _first_link(root, Path(os.path.relpath(path, root)).parts[:-1])


def read_regular(path: Path, limit: int, *, root: Path | None = None) -> bytes | None:
    """A regular file's bytes, or None when it holds more than `limit`. Never follows a link in its last part (nor, with
    `root`, in any folder between `root` and it), never waits on a FIFO or device, never reads more than `limit + 1`
    bytes; NotRegularError (naming the path) for anything that is not a regular file, and the OSError of a path that is
    not there or cannot be opened."""
    if root is not None and linked_folder(root, path):  # before the open: what is outside is never asked
        raise NotRegularError(f"{path} {NOT_REGULAR}")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as err:
        if err.errno == errno.ELOOP:  # O_NOFOLLOW's answer to a link
            raise NotRegularError(f"{path} {NOT_REGULAR}") from err
        raise
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):  # checked before fdopen, which refuses a directory on its own terms
        os.close(fd)
        raise NotRegularError(f"{path} {NOT_REGULAR}")
    with os.fdopen(fd, "rb") as f:
        data = None if st.st_size > limit else f.read(limit + 1)
    return None if data is None or len(data) > limit else data


def read_text(root: Path, rel: str, limit: int) -> str:
    """A repository file `rel` as UTF-8 text, read by `read_regular` under `root`; an OSError naming it when it holds
    more than `limit` bytes (UnicodeDecodeError when it is not UTF-8)."""
    data = read_regular(root / rel, limit, root=root)
    if data is None:
        raise OSError(f"{rel} is over {limit} bytes")
    return data.decode("utf-8")


def no_link(root: Path, rel: str, who: str) -> None:
    """Refuses a write through a symbolic link at `rel` or at any folder between `root` and it: a link committed there
    never sends `who`'s writes outside the repository. Called before the first write, so a refused write writes
    nothing."""
    link = _first_link(root, Path(rel).parts)
    if link:
        raise RefusedError(
            f"{link.relative_to(root).as_posix()} is a symbolic link; {who} writes only regular files in the repository"
        )


def listing(root: Path, rel: str) -> list[str]:
    """The names in the repository folder `rel`, sorted; none when it is not there, is not a folder, or it or a folder
    between `root` and it is a symbolic link (what is outside is never listed)."""
    if _first_link(root, Path(rel).parts):
        return []
    try:
        return sorted(os.listdir(root / rel))
    except OSError:
        return []
