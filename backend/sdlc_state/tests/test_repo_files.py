"""The one reader and the write check of the repository's own files (CLAUDE.md rules 19 and 21).

A committed symbolic link, in a file's place or in any folder between the root and the file, never sends a read or a
write outside the repository, and a FIFO or a device is never read. Stricter than sdlc-harness `21adf8c`, which follows
links: a departure, listed in `plan/port-ledger-m04.md`. This port's own cases.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sdlc_state import diagram_export
from sdlc_state.errors import RefusedError
from sdlc_state.repo_files import MAX_FILE_BYTES, NOT_REGULAR, NotRegularError, no_link, read_regular, read_text
from test_diagram_export import promptly


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A repository folder reached through a link of its own (macOS's /tmp is one): only what is under it is checked."""
    real = tmp_path / "real"
    (real / "docs").mkdir(parents=True)
    (real / "docs/a.md").write_text("é\n", encoding="utf-8")
    (tmp_path / "via").symlink_to(real)
    return tmp_path / "via"


def test_the_export_check_keeps_its_names() -> None:
    assert diagram_export.NotRegularError is NotRegularError
    assert diagram_export.NOT_REGULAR == NOT_REGULAR
    assert MAX_FILE_BYTES == 16 * 1024 * 1024


def test_read_regular_with_a_root_refuses_a_linked_folder_under_it_and_reads_through_none_above_it(
    root: Path, tmp_path: Path
) -> None:
    assert read_regular(root / "docs/a.md", 10, root=root) == "é\n".encode()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.md").write_text("outside\n")
    (root / "linked").symlink_to(outside)
    (root / "deep/er").mkdir(parents=True)
    (root / "deep/er/linked").symlink_to(outside)
    with promptly():
        for rel in ("linked/a.md", "linked/gone.md", "deep/er/linked/a.md"):
            with pytest.raises(NotRegularError, match=f"^{re.escape(str(root / rel))} {NOT_REGULAR}$"):
                read_regular(root / rel, 100, root=root)
    assert read_regular(root / "linked/a.md", 100) == b"outside\n"  # without a root, only the last part is checked


def test_read_text_reads_utf8_up_to_its_limit_naming_a_file_past_it(root: Path, tmp_path: Path) -> None:
    assert read_text(root, "docs/a.md", 3) == "é\n"
    with pytest.raises(OSError, match=r"^docs/a\.md is over 2 bytes$"):
        read_text(root, "docs/a.md", 2)
    (root / "docs/latin.md").write_bytes(b"\xe9\n")
    with pytest.raises(UnicodeDecodeError):
        read_text(root, "docs/latin.md", 10)
    (root / "docs/zero").symlink_to("/dev/zero")
    (root / "linked").symlink_to(tmp_path / "real/docs")
    with promptly():
        for rel in ("docs/zero", "linked/a.md"):
            with pytest.raises(NotRegularError):
                read_text(root, rel, 10)
    with pytest.raises(FileNotFoundError):
        read_text(root, "docs/gone.md", 10)


def test_no_link_refuses_a_link_in_any_part_of_the_path_naming_it(root: Path, tmp_path: Path) -> None:
    no_link(root, "docs/a.md", "plan md")
    no_link(root, "docs/new/b.md", "plan md")  # what is not there yet is no link
    (root / "docs/file").symlink_to(tmp_path / "anywhere")
    (root / "linked").symlink_to(tmp_path / "real/docs")
    for rel, link in (("docs/file", "docs/file"), ("linked/a.md", "linked"), ("linked", "linked")):
        with pytest.raises(RefusedError) as err:
            no_link(root, rel, "the plan write")
        assert (
            str(err.value) == f"{link} is a symbolic link; the plan write writes only regular files in the repository"
        )
