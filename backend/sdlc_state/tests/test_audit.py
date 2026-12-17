"""The audit chain and `audit verify` (REQ-GOV-004, REQ-POL-007; carried SH-10 §3, SDD §9.5).

Ported from sdlc-harness `21adf8c` `packages/cli/test/audit.test.ts` (M04 test 7) and the local-chain cases of
`m13-edges.test.ts`. Upstream's records come from its shipped audit-log hook; here `fixtures/audit/` holds chains that
hook (`plugins/sdlc-core/hooks/bin/audit-log.js` at `21adf8c`) wrote, so verify is checked against records it did not
write itself. The per-run writer is M06's policy plugin; shipping, watermarks and `--shipped` are M13's (D-52).
`plan/port-ledger-m04.md` maps every case.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from scratch import git
from sdlc_state.audit import append_cli_audit, audit_verify, cli_audit_ready
from sdlc_state.errors import RefusedError
from sdlc_state.sessions import squad_session

FIXTURES = Path(__file__).parent / "fixtures/audit"
RUN = ".harness/audit/SQS-default-01MA2F0HR3F1CW57B8C8HSS6VA/main-1ed8de85-a329-4b1a-b07b-239ad5cffff7.jsonl"


def scratch_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "i")
    return repo


def put(root: Path, path: str, text: str) -> Path:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text)
    return root / path


def recorded(tmp_path: Path, fixture: str = "hook-chain.jsonl") -> tuple[Path, Path]:
    """A repository whose audit log holds a chain the upstream hook wrote."""
    repo = scratch_repo(tmp_path)
    return repo, put(repo, RUN, (FIXTURES / fixture).read_text())


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def chain(n: int, extra: dict[str, Any] | None = None) -> str:
    """A chain of `n` records written whole, as m13-edges' helper writes one (JSON.stringify's compact form)."""
    prev = ""
    lines = []
    for seq in range(1, n + 1):
        body = {"seq": seq, "at": "2026-11-01T00:00:00.000Z", "event": "PostToolUse", **(extra or {}), "prevHash": prev}
        h = sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")))
        lines.append(json.dumps({**body, "hash": h}, ensure_ascii=False, separators=(",", ":")))
        prev = h
    return "\n".join(lines) + "\n"


# audit.test.ts: harness audit verify (M04 test 7)


def test_passes_an_intact_chain_the_hook_wrote(tmp_path: Path) -> None:  # audit 34
    repo, _ = recorded(tmp_path)
    r = audit_verify(repo)
    assert (r.ok, r.files, r.records, r.failures) == (True, 1, 3, [])


@pytest.mark.parametrize(
    "tamper",
    [
        lambda lines: [ln.replace('"Bash"', '"Edit"') if i == 1 else ln for i, ln in enumerate(lines)],
        lambda lines: [ln for i, ln in enumerate(lines) if i != 1],
        lambda lines: [lines[0], lines[2], lines[1]],
    ],
    ids=["modified", "removed", "reordered"],
)
def test_detects_a_modified_removed_or_reordered_record_and_names_it(tmp_path: Path, tamper: Any) -> None:  # 41
    repo, file = recorded(tmp_path)
    file.write_text("\n".join(tamper(file.read_text().strip().split("\n"))) + "\n")
    r = audit_verify(repo)
    assert not r.ok
    assert any(f.startswith(f"{RUN}:2: ") for f in r.failures), r.failures


def test_passes_when_there_is_nothing_recorded_yet(tmp_path: Path) -> None:  # audit 56
    r = audit_verify(scratch_repo(tmp_path))
    assert (r.ok, r.files, r.records) == (True, 0, 0)


# audit.test.ts: review of M04e (critic, validator)


def test_reports_a_line_that_is_not_a_json_object_instead_of_crashing(tmp_path: Path) -> None:  # audit 65
    repo, file = recorded(tmp_path)
    file.write_text(file.read_text().split("\n")[0] + "\nnull\n")
    assert f"{RUN}:2: not a JSON record" in audit_verify(repo).failures


def test_agrees_with_the_hook_on_the_squad_session_of_a_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # audit 73: the session cache the hook wrote with the fixture chain
    monkeypatch.delenv("HARNESS_SQUAD_SESSION_ID", raising=False)
    repo, file = recorded(tmp_path)
    put(repo, ".harness/tmp/sessions/current", (FIXTURES / "sessions-current").read_text())
    cached = json.loads(file.read_text().split("\n")[0])["squadSessionId"]
    assert squad_session(repo, "default") == cached


# audit.test.ts: critic re-check on 6cac61a


def test_verifies_the_main_checkouts_log_when_run_from_a_worktree(tmp_path: Path) -> None:  # audit 87
    repo, file = recorded(tmp_path)
    file.write_text("\n".join(file.read_text().split("\n")[:2]) + "\n")
    tree = repo / ".harness/worktrees/n3"
    git(repo, "worktree", "add", "-q", "-b", "wt", str(tree))
    r = audit_verify(tree)
    assert (r.ok, r.files, r.records) == (True, 1, 2)


def test_goes_on_checking_after_a_broken_line_as_the_hook_goes_on_recording(tmp_path: Path) -> None:  # audit 97
    repo, file = recorded(tmp_path, "hook-broken.jsonl")
    # the hook chained its next record on the broken line's SHA-256, from seq 1: only the broken line is reported
    assert audit_verify(repo).failures == [f"{RUN}:2: not a JSON record"]
    lines = file.read_text().strip().split("\n")
    file.write_text("\n".join([*lines[:2], lines[2].replace('"Bash"', '"Edit"')]) + "\n")
    failures = audit_verify(repo).failures
    assert f"{RUN}:2: not a JSON record" in failures
    assert f"{RUN}:3: the record was changed (hash)" in failures


# m13-edges.test.ts: the local chain


def test_a_cli_decision_is_never_appended_to_a_broken_chain(tmp_path: Path) -> None:  # m13-edges 222
    repo = scratch_repo(tmp_path)
    append_cli_audit(repo, "plan-budget", {"actor": "@tl"})
    path = repo / ".harness/audit/cli/plan-budget.jsonl"
    path.write_text(path.read_text() + "garbage\n")
    with pytest.raises(RefusedError, match="cannot record plan-budget"):
        append_cli_audit(repo, "plan-budget", {"actor": "@tl"})
    with pytest.raises(RefusedError, match="cannot record plan-budget"):
        cli_audit_ready(repo, "plan-budget")


def timed(run: Any) -> float:
    t = time.perf_counter()
    run()
    return (time.perf_counter() - t) * 1000


def test_audit_verify_reads_a_long_chain_in_linear_time(tmp_path: Path) -> None:  # m13-edges 308
    repo = scratch_repo(tmp_path)

    def at(n: int) -> float:
        put(repo, ".harness/audit/S/run.jsonl", chain(n))
        return timed(lambda: audit_verify(repo).failures == [] or pytest.fail("chain not intact"))

    at(1000)
    t1, t2 = at(20_000), at(40_000)
    assert t2 < 1000 or t2 / t1 < 3, f"{t1} ms, then {t2} ms"


def test_append_cli_audit_stays_linear_in_the_chains_length(tmp_path: Path) -> None:  # m13-edges 361
    repo = scratch_repo(tmp_path)

    def at(n: int) -> float:
        put(repo, ".harness/audit/cli/plan-budget.jsonl", chain(n, {"platform": "cli"}))
        return timed(lambda: append_cli_audit(repo, "plan-budget", {"actor": "@tl"}))

    at(1000)
    t1, t2 = at(20_000), at(40_000)
    assert t2 < 1000 or t2 / t1 < 3, f"{t1} ms, then {t2} ms"
    assert audit_verify(repo).failures == []


def test_a_record_nested_200000_deep_is_reported_as_unreadable(tmp_path: Path) -> None:  # m13-edges 379 (verify)
    repo = scratch_repo(tmp_path)
    deep = "[" * 200_000 + "]" * 200_000
    ok = chain(1, {"changeId": "CHG-0001"}).strip()
    first = json.loads(ok)
    line = f'{{"seq":2,"at":"x","changeId":"CHG-0001","x":{deep},"prevHash":"{first["hash"]}","hash":"h"}}'
    put(repo, ".harness/audit/S/run.jsonl", f"{ok}\n{line}\n")
    assert ".harness/audit/S/run.jsonl:2: the record is unreadable (nested too deeply)" in audit_verify(repo).failures


# The CLI's own chains (upstream's appendCliAudit; its first caller, plan budget, is M13's)


def test_a_cli_record_is_chained_as_the_hook_chains_one(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    append_cli_audit(repo, "plan-budget", {"actor": "@tl"})
    append_cli_audit(repo, "plan-budget", {"actor": "@po"})
    lines = (repo / ".harness/audit/cli/plan-budget.jsonl").read_text().split("\n")
    assert lines[2] == ""
    first, second = json.loads(lines[0]), json.loads(lines[1])
    assert list(first) == ["seq", "at", "event", "platform", "actor", "prevHash", "hash"]
    assert (first["seq"], first["event"], first["platform"], first["prevHash"]) == (1, "plan-budget", "cli", "")
    assert (second["seq"], second["actor"], second["prevHash"]) == (2, "@po", first["hash"])
    body = {k: v for k, v in first.items() if k != "hash"}
    assert first["hash"] == sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")))
    assert audit_verify(repo).records == 2


def test_cli_audit_refuses_an_event_that_is_no_file_name_and_fields_that_would_break_the_chain(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    for event in ("../x", "a/b", "", "-x", "A"):
        with pytest.raises(ValueError, match="event"):
            append_cli_audit(repo, event, {})
    for key in ("seq", "prevHash", "hash"):
        with pytest.raises(ValueError, match=key):
            append_cli_audit(repo, "plan-budget", {key: 1})
    assert not (repo / ".harness/audit").exists()


def test_cli_audit_ready_passes_a_missing_or_intact_chain(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    cli_audit_ready(repo, "plan-budget")
    append_cli_audit(repo, "plan-budget", {"actor": "@tl"})
    cli_audit_ready(repo, "plan-budget")


# Departures, each stricter than JavaScript's reading (ledger, PR 6a)


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ('{"seq":1,"x":NaN,"prevHash":"","hash":"h"}', "not a JSON record"),
        ('{"seq":1,"x":Infinity,"prevHash":"","hash":"h"}', "not a JSON record"),
        ('{"seq":1,"x":1e400,"prevHash":"","hash":"h"}', "not a JSON record"),
        ('{"seq":1,"x":-1e400,"prevHash":"","hash":"h"}', "not a JSON record"),
        ('{"seq":true,"prevHash":"","hash":"h"}', "seq true, expected 1"),
        ('{"seq":1.0,"prevHash":"","hash":"h"}', "seq 1.0, expected 1"),
        ('{"seq":null,"prevHash":"","hash":"h"}', "seq null, expected 1"),
        ('{"seq":"1","prevHash":"","hash":"h"}', "seq 1, expected 1"),
        ('{"prevHash":"","hash":"h"}', "seq undefined, expected 1"),
    ],
)
def test_json_python_reads_but_javascript_does_not_is_no_record(tmp_path: Path, line: str, why: str) -> None:
    repo = scratch_repo(tmp_path)
    put(repo, ".harness/audit/S/run.jsonl", line + "\n")
    assert audit_verify(repo).failures == [f".harness/audit/S/run.jsonl:1: {why}"]


def test_bytes_that_are_not_utf8_are_reported_not_raised(tmp_path: Path) -> None:
    repo, file = recorded(tmp_path)
    file.write_bytes(file.read_bytes().replace(b'"Bash"', b'"B\xffsh"', 1))
    assert audit_verify(repo).failures == [f"{RUN}:1: the record was changed (hash)"]


def test_only_line_feeds_end_a_record(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    put(repo, ".harness/audit/S/run.jsonl", chain(1, {"note": f"a{chr(0x2028)}b{chr(0x2029)}c{chr(0x85)}d"}))
    assert audit_verify(repo).failures == []


def test_a_shipping_watermark_fails_naming_m13(tmp_path: Path) -> None:  # m13-edges 138's verify half, D-52
    repo = scratch_repo(tmp_path)
    put(repo, ".harness/audit/S/run.jsonl", chain(2))
    put(repo, ".harness/audit/S/run.jsonl.shipped.json", json.dumps({"seq": 2, "hash": "x", "at": ""}))
    assert audit_verify(repo).failures == [
        ".harness/audit/S/run.jsonl.shipped.json: a shipping watermark is checked against the audit store, which comes "
        "in M13 (D-52)"
    ]


def test_a_chain_behind_a_symbolic_link_is_not_read(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    outside = put(tmp_path, "elsewhere/run.jsonl", "garbage\n")
    (repo / ".harness/audit/S").mkdir(parents=True)
    os.symlink(outside, repo / ".harness/audit/S/run.jsonl")
    os.symlink(outside.parent, repo / ".harness/audit/T")
    r = audit_verify(repo)
    assert (r.ok, r.files) == (True, 0)


def test_a_record_javascript_wrote_with_a_lone_surrogate_and_non_ascii_text_verifies(tmp_path: Path) -> None:
    # written by Node's JSON.stringify: a lone surrogate escaped, é and U+2028 as they are
    repo = scratch_repo(tmp_path)
    note = f"a\\ud800b{chr(0xE9)}{chr(0x2028)}"
    line = (
        f'{{"seq":1,"at":"2026-11-01T00:00:00.000Z","event":"PostToolUse","note":"{note}","prevHash":"",'
        '"hash":"3f8ab8827a05ffbb9231537f534a4e835f2c518254f376ff7ca0ec4bff9aa42c"}'
    )
    put(repo, ".harness/audit/S/run.jsonl", line + "\n")
    assert audit_verify(repo).failures == []


# Review of PR 6a (critic, validator)


def test_a_relinked_record_breaks_the_chain_at_its_prev_hash(tmp_path: Path) -> None:
    # record 2 removed; record 3 renumbered and rehashed, its prevHash still record 2's
    repo = scratch_repo(tmp_path)
    first, _, third = (json.loads(line) for line in chain(3).strip().split("\n"))
    body = {k: v for k, v in third.items() if k != "hash"} | {"seq": 2}
    relinked = {**body, "hash": sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")))}
    lines = [json.dumps(r, separators=(",", ":")) for r in (first, relinked)]
    put(repo, ".harness/audit/S/run.jsonl", "\n".join(lines) + "\n")
    assert audit_verify(repo).failures == [".harness/audit/S/run.jsonl:2: prevHash does not match the record before it"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any folder")
def test_a_folder_it_cannot_read_fails_verify(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    put(repo, ".harness/audit/S/run.jsonl", "garbage\n")
    locked = repo / ".harness/audit/S"
    locked.chmod(0)
    try:
        failures = audit_verify(repo).failures
    finally:
        locked.chmod(0o755)
    assert len(failures) == 1
    assert failures[0].startswith(".harness/audit/S: cannot be read")


def test_the_cli_appender_never_writes_through_a_symbolic_link(tmp_path: Path) -> None:
    for linked in (".harness/audit", ".harness/audit/cli", ".harness/audit/cli/plan-budget.jsonl"):
        base = tmp_path / linked.replace("/", "_")
        base.mkdir()
        repo = scratch_repo(base)
        outside = base / "outside"
        outside.mkdir()
        target = outside if not linked.endswith(".jsonl") else outside / "chain.jsonl"
        (repo / linked).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, repo / linked)
        with pytest.raises(RefusedError, match="symbolic link"):
            append_cli_audit(repo, "plan-budget", {"actor": "@tl"})
        assert list(outside.iterdir()) == []


def test_numbers_are_hashed_as_written_by_this_writer(tmp_path: Path) -> None:
    # the hook's records hold strings and integers only; a float field is hashed as Python writes it (ledger)
    repo = scratch_repo(tmp_path)
    append_cli_audit(repo, "plan-budget", {"usd": 0.00001, "n": 2})
    assert audit_verify(repo).failures == []


def test_a_seq_with_control_characters_is_shown_escaped(tmp_path: Path) -> None:
    # a hand-edited chain's text reaches the command's output only with its control characters escaped
    repo = scratch_repo(tmp_path)
    put(repo, ".harness/audit/S/run.jsonl", '{"seq":"\\u001b[31m1\\u009b","prevHash":"","hash":"h"}\n')
    assert audit_verify(repo).failures == [".harness/audit/S/run.jsonl:1: seq \\u001b[31m1\\u009b, expected 1"]


def test_a_chain_file_name_with_control_characters_is_shown_escaped(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    put(repo, f".harness/audit/S{chr(0x1B)}[2J/run{chr(0x07)}.jsonl", "garbage\n")
    assert audit_verify(repo).failures == [".harness/audit/S\\u001b[2J/run\\u0007.jsonl:1: not a JSON record"]
