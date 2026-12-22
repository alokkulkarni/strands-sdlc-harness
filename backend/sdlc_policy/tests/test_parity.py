"""Parity with sdlc-harness 21adf8c's policy hooks (SDD §9.3; plan/port-ledger-m05.md, PR 5b).

`data/parity/inventory.jsonl` lists every upstream hook case, one row per `it(...)`, with its class:
  a: ported as a unit test here, so a test or the ledger cites it (`file.test.ts:<line>`);
  b: replayed: its calls are in `data/parity/calls.jsonl`;
  c: carried to 5c or M06, so the ledger cites it;
  d: no counterpart here, and the row's note says why;
  e: maps to a module's own tests, and the row's note names them.
`calls.jsonl` holds each call with upstream's answer and ours, recorded through `rules.RULES` with a clean state; a
row that is a property, not a call, names the test that covers it (`covered_by`)."""

import json
import posixpath
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from sdlc_policy import rules
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import Bundle, compile_bundle
from sdlc_policy.engine import Call, PolicyEngine, Run
from sdlc_policy.state import Branches, Node, Spend

REPO = Path(__file__).resolve().parents[3]
TESTS = Path(__file__).resolve().parent
DATA = TESTS / "data" / "parity"
LEDGER = REPO / "plan" / "port-ledger-m05.md"
NODE = "feature/CHG-0001-x--N01"

ROWS = [json.loads(line) for line in (DATA / "calls.jsonl").read_text().splitlines()]
CALLS = [row for row in ROWS if "covered_by" not in row]
INVENTORY = [json.loads(line) for line in (DATA / "inventory.jsonl").read_text().splitlines()]

# Upstream denies, ours allows: each a known gap the ledger records (PR 5a's general-purpose-runtime item: a runner
# that names a package is not closed by parsing, and the sandbox, which holds no GitHub credentials, is the control;
# `.claude/settings.json` is not ported, as no Claude settings file exists in a Strands run).
KNOWN_GAPS = {
    ("intent-accept-pr.test.ts:24", "pnpm exec sdlc intent accept intent/x.md --pr 3"),
    ("intent-accept-pr.test.ts:24", "npx sdlc intent accept intent/x.md --pr 3"),
    ("m04b-review2.test.ts:114", "node node_modules/@SDLC-harness/CLI/dist/bin.js merge"),
    ("m04b-review2.test.ts:114", "node node_modules/@sdlc-harness/cli/dist/bin.js merge"),
    ("allowlist.test.ts:285", "npx -y @sdlc-harness/cli merge"),
    ("allowlist.test.ts:285", "npx @harness-sdlc/cli@1.0.0 merge"),
    ("m04b-review1.test.ts:31", "npx ./node_modules/@sdlc-harness/cli merge"),
    ("m04b-review1.test.ts:31", "npx file:./node_modules/@sdlc-harness/cli merge"),
    ("round4.test.ts:128", "pnpm exec node_modules/.bin/git-push origin HEAD:main"),
    ("m16-hooks.test.ts:356", "/workspace/.claude/settings.json"),
}


class Clean:
    """A worktree with no links and nothing frozen, the run on its running node's branch, nothing spent: what every
    upstream case assumes unless it says otherwise. A call's `state` names what it changes (only `head` so far)."""

    def __init__(self, agent: str, head: str = NODE) -> None:
        self.agent, self.head = agent, head

    def resolve(self, path: str) -> str | None:
        return posixpath.normpath(path)

    def committed(self, paths: Sequence[str]) -> Mapping[str, str]:
        return dict.fromkeys(paths, "")

    def frozen(self) -> Mapping[str, str]:
        return {}

    def branch(self) -> str | None:
        return self.head

    def branches(self) -> Branches:
        return Branches(("develop", "main", "release/*"), ("harness-state",))

    def node(self, node_id: str) -> Node | None:
        return Node("running", self.agent, NODE, live=True)

    def scope(self) -> Mapping[str, Mapping[str, Sequence[str]]]:
        return {}

    def spend(self) -> Sequence[Spend]:
        return ()

    def statuses(self) -> Mapping[str, str]:
        return {}

    def plan_status(self) -> str:
        return "active"

    def verdict_runs(self) -> frozenset[str]:
        return frozenset()


@pytest.fixture(scope="module")
def bundle() -> Bundle:
    return compile_bundle(REPO)


def replay(bundle: Bundle, row: Mapping[str, Any]) -> tuple[str, str]:
    sink = MemorySink()
    head = row.get("state", {}).get("head", NODE)
    engine = PolicyEngine(bundle, sink=sink, rules=rules.RULES, state=lambda run: Clean(run.agent, head))
    engine.decide(
        Call(row["tool"], row["arguments"]), Run("r", row["agent"], "core", "lite", NODE, "", "CHG-0001", "N01")
    )
    record = sink.records[-1]
    return record.decision, record.rule


@pytest.mark.parametrize("row", CALLS, ids=[f"{n}-{row['upstream']}" for n, row in enumerate(CALLS)])
def test_each_upstream_call_gets_the_recorded_answer(bundle: Bundle, row: Mapping[str, Any]) -> None:
    assert replay(bundle, row) == (row["decision"], row["rule"])


def test_ours_allows_what_upstream_denied_only_where_the_ledger_records_a_gap() -> None:
    under = {
        (row["upstream"], row["arguments"].get("command") or row["arguments"].get("path"))
        for row in CALLS
        if row["upstream_expect"] == "deny" and row["decision"] == "allow"
    }
    assert under == KNOWN_GAPS


def test_every_covered_by_names_a_test() -> None:
    names = set(re.findall(r"^def (test_\w+)\(", "".join(p.read_text() for p in TESTS.glob("test_*.py")), re.M))
    covered = {row["covered_by"] for row in ROWS if "covered_by" in row}
    assert covered and covered <= names, covered - names


def cited(text: str) -> set[tuple[str, int]]:
    """`file.test.ts:12`, its continuations (`, :40`), and ranges (`:418-543`, en dash too) in tests and the ledger."""
    found: set[tuple[str, int]] = set()
    for match in re.finditer(
        r"([\w.-]+\.test\.ts)((?::\d+(?:[\u2013-]\d+)?)(?:(?:,|;| and)\s*:\d+(?:[\u2013-]\d+)?)*)", text
    ):
        for start, end in re.findall(r":(\d+)(?:[\u2013-](\d+))?", match.group(2)):
            found.update((match.group(1), line) for line in range(int(start), int(end or start) + 1))
    return found


def test_every_upstream_case_has_its_disposition() -> None:
    tests = cited("".join(p.read_text() for p in TESTS.glob("test_*.py")))
    ledger = cited(LEDGER.read_text())
    replayed = {row["upstream"] for row in ROWS}
    missing = []
    for row in INVENTORY:
        case = (row["file"], row["line"])
        place = {
            "a": case in tests | ledger,
            "b": f"{row['file']}:{row['line']}" in replayed,
            "c": case in ledger | tests,
            "d": bool(row["note"].strip()),
            "e": bool(row["note"].strip()),
        }[row["class"]]
        if not place:
            missing.append(f"{row['class']} {row['file']}:{row['line']} {row['title'][:60]}")
    assert not missing, "\n".join(missing)
