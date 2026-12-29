"""The audit chain: `audit verify`, the CLI's own chains, the memory audit log (REQ-GOV-004, REQ-POL-007, REQ-STA-006).

Ported from sdlc-harness `21adf8c` `packages/cli/src/audit.ts` (carried SH-10 §3, SDD §9.5). A chain is one `.jsonl`
file; a record holds `seq` (from 1), `prevHash` (the previous record's `hash`, `""` for the first) and `hash`, the
SHA-256 of its own JSON without `hash` as JavaScript's `JSON.stringify` writes the strings and integers the hook's
records hold (a float is written as Python writes it, ledger PR 6a). Every chain below the main
checkout's `.harness/audit/` is checked, and so is the memory audit log, one chain per repository on its state branch
(`.harness/audit/memory/deletions.jsonl`, SDD §8, D-52), written with git plumbing so it never reaches a working tree.

The per-run writer is `RunChain` (M06; the runtime's sink maps each decision onto it). Not here, each where it comes
(D-52): shipping, its
watermarks and `--shipped` (M13), so a watermark fails verify naming M13; `auditRefs` (M13, with the store).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sdlc_state.errors import RefusedError
from sdlc_state.git import MAX_SAFE_READ, GitError, safe_git, safe_git_bytes
from sdlc_state.plan_create import load_config
from sdlc_state.plan_dag import iso
from sdlc_state.refs import assert_branch_name
from sdlc_state.state import Write, state_tip, write_state

AUDIT = ".harness/audit"
MEMORY_LOG = f"{AUDIT}/memory/deletions.jsonl"
SHIPPED = ".shipped.json"
# the most of the memory log a read holds (git's output; a bigger log is reported, never read in part)
MAX_LOG_BYTES = MAX_SAFE_READ

_NAME = re.compile(r"[a-z][a-z0-9-]+")  # an event or agent ID: one safe path segment
_SHA256 = re.compile(r"[0-9a-f]{64}")
_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")
_CHAINED = ("seq", "prevHash", "hash")


@dataclass
class AuditReport:
    """What `audit verify` found: the chain files and records read, and each broken link."""

    files: int = 0
    records: int = 0
    failures: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures


@dataclass
class _Chain:
    lines: list[str]
    records: list[dict[str, Any] | None]
    failures: list[str]


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _no_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")  # JSON.parse refuses NaN and Infinity; json.loads would take them


def _finite(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):  # 1e400: no float holds it, and json.dumps refuses to write it back
        raise ValueError(f"{text} is out of range")
    return value


def _dumps(value: object) -> str:
    """JSON as JavaScript's `JSON.stringify` writes it: compact, non-ASCII as is, a lone surrogate escaped."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return _LONE_SURROGATE.sub(lambda m: f"\\u{ord(m.group()):04x}", text)


def hash_of(record: Mapping[str, Any]) -> str | None:
    """The SHA-256 of a record's JSON without its `hash` (how it was chained); None when it cannot be serialised."""
    try:
        return _sha256(_dumps({k: v for k, v in record.items() if k != "hash"}))
    except RecursionError:
        return None


def _parse(line: str) -> tuple[dict[str, Any] | None, bool]:
    """A line's JSON object, or None; and whether it was too deeply nested to read."""
    try:
        value = json.loads(line, parse_constant=_no_constant, parse_float=_finite)
    except RecursionError:
        return None, True
    except ValueError:
        return None, False
    return (value if isinstance(value, dict) else None), False


_ABSENT = object()


def _shown(value: object) -> str:
    """A value as JavaScript's `String()` shows it in upstream's messages, a character that does not print as `\\uXXXX`
    (the text is a hand-edited file's, and the command prints it)."""
    if value is _ABSENT:
        return "undefined"
    return _printable(value if isinstance(value, str) else _dumps(value))


def _printable(text: str) -> str:
    """`text` with each character that does not print as `\\uXXXX`: repository content never drives a terminal."""
    return "".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in text)


def _check_chain(text: str, where: str) -> _Chain:
    """One chain, checked as the hook writes it (carried SH-10 §3). A line that is no JSON record is reported, and the
    records after it are checked as the hook chains them (on that line's hash, from seq 1); any other break ends the
    check, as the records after it cannot be trusted. Only a line feed ends a line, as in JavaScript's split."""
    lines = [line for line in text.split("\n") if line != ""]
    out = _Chain(lines, [], [])
    prev, seq = "", 1
    for i, line in enumerate(lines, 1):
        at = f"{where}:{i}"
        record, deep = _parse(line)
        own = hash_of(record) if record is not None else None
        if record is not None and own is None:
            record, deep = None, True
        out.records.append(record)
        if record is None:
            out.failures.append(
                f"{at}: the record is unreadable (nested too deeply)" if deep else f"{at}: not a JSON record"
            )
            prev, seq = _sha256(line), 1
            continue
        got = record.get("seq", _ABSENT)
        if type(got) is not int or got != seq:  # True == 1 in Python, never in JavaScript
            out.failures.append(f"{at}: seq {_shown(got)}, expected {seq}")
        elif record.get("prevHash") != prev:
            out.failures.append(f"{at}: prevHash does not match the record before it")
        elif record.get("hash") != own:
            out.failures.append(f"{at}: the record was changed (hash)")
        else:
            prev, seq = str(record["hash"]), seq + 1
            continue
        break
    return out


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8", errors="replace")


def _files_in(top: Path, failures: list[str]) -> list[str]:
    """Every regular file below `top`, relative and `/`-separated, sorted; never through a symbolic link. A folder it
    cannot read is a failure (Node's recursive readdir throws there), never skipped."""
    if top.is_symlink() or not top.is_dir():
        return []
    found = []

    def unreadable(err: OSError) -> None:
        folder = Path(err.filename or top).relative_to(top).as_posix()
        where = _printable(f"{AUDIT}{'' if folder == '.' else '/' + folder}")
        failures.append(f"{where}: cannot be read ({err.strerror})")

    for at, _dirs, files in os.walk(top, onerror=unreadable):  # a linked directory is listed, never entered
        for name in files:
            path = Path(at) / name
            if stat.S_ISREG(path.lstat().st_mode):
                found.append(path.relative_to(top).as_posix())
    return sorted(found)


def audit_dir(checkout: Path | str) -> tuple[Path, Path]:
    """The main checkout and its `.harness/audit`: every work tree's runs are recorded there."""
    root = Path(checkout)
    try:
        root = Path(safe_git(checkout, ["rev-parse", "--path-format=absolute", "--git-common-dir"])).parent
    except GitError:
        pass  # not a git checkout: its own
    return root, root / AUDIT


def _state_branch(root: Path) -> str:
    config = load_config(root)
    g = config.get("git")
    return assert_branch_name(
        root, (g if isinstance(g, dict) else {}).get("stateBranch", "harness-state"), "git.stateBranch"
    )


def _blob(root: Path, tip: str, path: str) -> str | None:
    """A file on the state branch at `tip`, untrimmed; None when absent. GitError when it cannot be read."""
    if not safe_git(root, ["ls-tree", "--name-only", tip, "--", path]):
        return None
    return safe_git_bytes(root, ["cat-file", "blob", f"{tip}:{path}"], limit=MAX_LOG_BYTES).decode("utf-8", "replace")


def _add(report: AuditReport, chain: _Chain) -> None:
    report.files += 1
    report.records += len(chain.lines)
    report.failures.extend(chain.failures)


def audit_verify(checkout: Path | str, *, folder: Path | str | None = None) -> AuditReport:
    """`sdlc audit verify` (REQ-GOV-004, D-51): every `.jsonl` below the main checkout's `.harness/audit/` is a chain of
    its own; a modified, removed, inserted or reordered record breaks it at that line. The memory audit log is read
    from the state branch as this checkout last fetched it (a write fetches first). A shipping watermark fails: it is
    checked against the audit store, which comes in M13 (D-52). Given `folder` (`--dir`: a worker's run volume's
    `audit/`, owner 2026-12-23), the chains below it are checked instead, and nothing else."""
    top = Path(folder) if folder is not None else audit_dir(checkout)[1]
    label = "audit" if folder is not None else AUDIT
    report = AuditReport()
    if folder is not None and (top.is_symlink() or not top.is_dir()):  # a named folder with nothing to check fails
        what = "a symbolic link" if top.is_symlink() else "not a folder" if top.exists() else "missing"
        report.failures.append(f"{_printable(label)} ({top}) is {what}: nothing to verify")
        return report
    names = _files_in(top, report.failures)
    if folder is not None and not any(n.endswith(".jsonl") for n in names) and not report.failures:
        report.failures.append(f"{_printable(label)} ({top}) holds no run chain: nothing to verify")
    for name in names:
        if name.endswith(".jsonl"):
            _add(report, _check_chain(_read(top / name), _printable(f"{label}/{name}")))
        elif name.endswith(f".jsonl{SHIPPED}"):
            where = _printable(f"{label}/{name}")
            report.failures.append(
                f"{where}: a shipping watermark is checked against the audit store, which comes in M13 (D-52)"
            )
    if folder is not None:
        return report
    here = Path(checkout)
    try:
        here = Path(safe_git(checkout, ["rev-parse", "--show-toplevel"]))  # from a subfolder: its checkout
    except GitError:
        pass
    if not (here / ".harness/config.yaml").exists():
        return report  # not onboarded: no state branch to read
    branch = _state_branch(here)
    tip = state_tip(here, branch, fetch=False)
    where = f"{branch}:{MEMORY_LOG}"
    try:
        text = _blob(here, tip, MEMORY_LOG) if tip else None
    except GitError as err:
        report.failures.append(f"{where}: cannot be read ({err})")
        return report
    if text is not None:
        _add(report, _check_chain(text, where))
    return report


def _extended(text: str, chain: _Chain, fields: Mapping[str, Any]) -> tuple[str, int]:
    """The chain's text with one record appended (seq and prevHash from its last record) and the new seq."""
    last = chain.records[-1] if chain.records else None
    prev = last.get("hash") if last else None
    body = {"seq": len(chain.lines) + 1, **fields, "prevHash": prev if isinstance(prev, str) else ""}
    line = _dumps({**body, "hash": _sha256(_dumps(body))})
    sep = "\n" if text and not text.endswith("\n") else ""
    return f"{text}{sep}{line}\n", body["seq"]


_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


class RunChain:
    """One agent run's chain (SDD §9.5; D-52: the per-run writer is M06's): `.harness/audit/<squadSessionId>/
    <agentRunId>.jsonl` in the main checkout (carried SH-10 §3), so `audit verify` checks it. The chain is read once,
    so a resumed run continues it; a broken one is refused, never forked. One writer per run; its appends are
    serialized, as a web_fetch hop is decided from a worker thread. Each record is `at` and the caller's fields."""

    def __init__(self, checkout: Path | str, squad_session_id: str, agent_run_id: str) -> None:
        root, top = audit_dir(checkout)
        self._open(root, top, (root / ".harness", top), squad_session_id, agent_run_id)

    @classmethod
    def on_volume(cls, volume: Path | str, squad_session_id: str, agent_run_id: str) -> RunChain:
        """A worker run's chain (owner 2026-12-23): `<run volume>/audit/<squadSessionId>/<agentRunId>.jsonl`, beside
        the run's sessions and never mounted into a container, as a run's git directory is its own (SDD §6.1);
        `audit verify --dir` checks it, and M07 ships it."""
        chain = cls.__new__(cls)
        root = Path(volume)
        chain._open(root, root / "audit", (root / "audit",), squad_session_id, agent_run_id)
        return chain

    def _open(self, root: Path, top: Path, above: tuple[Path, ...], squad_session_id: str, agent_run_id: str) -> None:
        for what, name in (("squadSessionId", squad_session_id), ("agentRunId", agent_run_id)):
            if not isinstance(name, str) or not _SEGMENT.fullmatch(name):
                raise ValueError(f"{what} {json.dumps(name)} is not one safe path segment")
        self.agent_run_id = agent_run_id
        self._path = top / squad_session_id / f"{agent_run_id}.jsonl"
        where = self._path.relative_to(root).as_posix()
        for p in (*above, top / squad_session_id, self._path):
            if p.is_symlink():  # verify never reads through a link, so a record written through one would go unchecked
                raise RefusedError(f"cannot record the run: {p.relative_to(root).as_posix()} is a symbolic link")
        text = _read(self._path) if self._path.exists() else ""
        chain = _check_chain(text, where)
        if chain.failures:
            raise RefusedError(f"cannot record the run: {chain.failures[0]} (sdlc audit verify)")
        last = chain.records[-1] if chain.records else None
        self._seq, self._prev = len(chain.lines), str(last["hash"]) if last else ""
        self._lock = threading.Lock()

    def append(self, fields: Mapping[str, Any]) -> int:
        """Appends one record and returns its seq."""
        named = [k for k in _CHAINED if k in fields]
        if named:
            raise ValueError(f"fields may not set {', '.join(named)}: the chain sets them")
        with self._lock:
            body = {"seq": self._seq + 1, "at": iso(datetime.now(UTC)), **fields, "prevHash": self._prev}
            digest = _sha256(_dumps(body))
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as f:
                f.write(_dumps({**body, "hash": digest}) + "\n")
            self._seq, self._prev = body["seq"], digest
            return self._seq


def _event(event: str) -> None:
    if not isinstance(event, str) or not _NAME.fullmatch(event):
        raise ValueError(f"event {json.dumps(event)} is not a name: lowercase letters, digits and hyphens")


def _cli_chain(checkout: Path | str, event: str) -> tuple[Path, str, _Chain]:
    _root, top = audit_dir(checkout)
    path = top / "cli" / f"{event}.jsonl"
    for p in (top, top / "cli", path):
        if p.is_symlink():  # verify never reads through a link, so a record written through one would go unchecked
            raise RefusedError(f"cannot record {event}: {p.relative_to(_root).as_posix()} is a symbolic link")
    text = _read(path) if path.exists() else ""
    chain = _check_chain(text, f"{AUDIT}/cli/{event}.jsonl")
    if chain.failures:
        raise RefusedError(f"cannot record {event}: {chain.failures[0]} (sdlc audit verify)")
    return path, text, chain


def append_cli_audit(checkout: Path | str, event: str, fields: Mapping[str, Any]) -> None:
    """A person's decision the CLI records (upstream's `appendCliAudit`; its first caller, plan budget, is M13's), as a
    record of its own chain `.harness/audit/cli/<event>.jsonl` in the main checkout, chained as the hook chains, so
    `audit verify` checks it. A chain it cannot extend (broken) is refused, never forked; so are fields that would set
    the chain's own keys."""
    _event(event)
    named = [k for k in _CHAINED if k in fields]
    if named:
        raise ValueError(f"fields may not set {', '.join(named)}: the chain sets them")
    path, text, chain = _cli_chain(checkout, event)
    record = {"at": iso(datetime.now(UTC)), "event": event, "platform": "cli", **fields}
    new, _seq = _extended(text, chain, record)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(new[len(text) :])


def cli_audit_ready(checkout: Path | str, event: str) -> None:
    """Refuses when `append_cli_audit` could not extend the event's chain (checked before the decision it records)."""
    _event(event)
    _cli_chain(checkout, event)


def record_memory_deletion(
    checkout: Path | str, *, maintainer: str, agent: str, entry_sha256: str, at: datetime | None = None
) -> int:
    """Records a maintainer's deletion of a memory entry (REQ-STA-006, SDD §8) in the repository's memory audit log on
    its state branch and returns the record's seq. The record names the maintainer, the agent role, the time and the
    entry's SHA-256, never its content. A broken log refuses the record (sdlc audit verify names the break)."""
    if not isinstance(maintainer, str) or not maintainer or len(maintainer) > 256 or not maintainer.isprintable():
        raise ValueError("maintainer must be the maintainer's login: printable text, at most 256 characters")
    if not isinstance(agent, str) or not _NAME.fullmatch(agent):
        raise ValueError(f"agent {json.dumps(agent)} is not an agent ID")
    if not isinstance(entry_sha256, str) or not _SHA256.fullmatch(entry_sha256):
        raise ValueError("entry_sha256 must be the entry's SHA-256: 64 lowercase hex digits")
    root = Path(checkout)
    branch = _state_branch(root)
    record = {
        "at": iso(at or datetime.now(UTC)),
        "event": "memory-delete",
        "maintainer": maintainer,
        "agent": agent,
        "entrySha256": entry_sha256,
    }

    def build(tip: str) -> Write[int]:
        where = f"{branch}:{MEMORY_LOG}"
        try:
            text = _blob(root, tip, MEMORY_LOG) or ""
        except GitError as err:
            raise RefusedError(f"cannot record memory-delete: {where} cannot be read ({err})") from None
        chain = _check_chain(text, where)
        if chain.failures:
            raise RefusedError(f"cannot record memory-delete: {chain.failures[0]} (sdlc audit verify)")
        new, seq = _extended(text, chain, record)
        return Write({MEMORY_LOG: new}, f"chore(harness): memory audit {seq}: an entry of {agent} deleted", seq)

    return write_state(root, branch, build)
