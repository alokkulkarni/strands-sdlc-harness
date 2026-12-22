"""The stateful rules (SDD §9.3) through the engine, with a fake run state. Each case names the sdlc-harness `21adf8c`
`packages/hooks-runtime/test` case it ports (`file:line`)."""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from sdlc_policy import rules
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import Bundle, compile_bundle
from sdlc_policy.engine import Allow, Call, Deny, PolicyEngine, Run

REPO = Path(__file__).resolve().parents[3]
SPEC = "docs/specs/CHG-0001/sdd.md"


@dataclass
class FakeState:
    frozen_files: Mapping[str, str] = field(default_factory=dict)
    links: Mapping[str, str | None] = field(default_factory=dict)  # a sandbox path → where it leads (None: outside)
    unreadable: str = ""
    broken_links: bool = False
    commits: Mapping[str, str] | None = None  # what a commit records (file → text it adds); default: the named paths

    def resolve(self, path: str) -> str | None:
        if self.broken_links:
            raise ValueError("/workspace/a leads through links too deep to follow")
        return self.links.get(path, path)

    def committed(self, paths: Sequence[str]) -> Mapping[str, str]:
        return {path: "" for path in paths} if self.commits is None else self.commits

    def frozen(self) -> Mapping[str, str]:
        if self.unreadable:
            raise ValueError(self.unreadable)
        return self.frozen_files


@pytest.fixture(scope="module")
def bundle() -> Bundle:
    return compile_bundle(REPO)


def decide(bundle: Bundle, state: FakeState, tool: str, arguments: Mapping[str, object], **run: str) -> Allow | Deny:
    engine = PolicyEngine(bundle, sink=MemorySink(), rules=rules.RULES, state=lambda r: state)
    if tool in ("write", "edit"):
        arguments = {"content": "x = 1\n", **arguments}
    return engine.decide(Call(tool, arguments), replace(JAVA, **run))


def rule_of(decision: Allow | Deny) -> str:
    assert isinstance(decision, Deny), decision
    return decision.rule


FROZEN = FakeState(frozen_files={SPEC: "CHG-0001"})
JAVA = Run("run-1", "sdlc-backend/java-engineer", "core", "lite", "feature/CHG-0001-x/N01", "", "CHG-0001", "N01")
SECRET = "".join(["sk-ant-", "api03-", "Xq7Lm2Pz9Rt4Vb8Nc1Kd6Hf3Jg5Ws0Ye"])  # built, so no key-shaped literal


# --- spec-integrity: frozen files ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("tool", "path"), [("write", SPEC), ("edit", f"/workspace/{SPEC}")])
def test_a_frozen_file_is_not_written_by_relative_or_absolute_path(bundle: Bundle, tool: str, path: str) -> None:
    """guards.test.ts:148, m04d.test.ts:482; refreeze-spec-integrity.test.ts:28 (the reason names the draft folder)."""
    decision = decide(bundle, FROZEN, tool, {"path": path})
    assert rule_of(decision) == "spec-integrity"
    assert isinstance(decision, Deny) and "docs/proposals/CHG-0001/supersede-<n>/" in decision.reason


def test_a_freeze_binds_on_any_branch_and_other_files_stay_writable(bundle: Bundle) -> None:
    """guards.test.ts:177, m04c.test.ts:237; refreeze-spec-integrity.test.ts:28 (the draft itself is writable)."""
    assert rule_of(decide(bundle, FROZEN, "write", {"path": SPEC}, branch="feature/other")) == "spec-integrity"
    assert decide(bundle, FROZEN, "write", {"path": "src/main/A.java"}) == Allow()
    assert decide(bundle, FROZEN, "write", {"path": "docs/proposals/CHG-0001/supersede-1/sdd.md"}) == Allow()


def test_no_freeze_leaves_every_write_alone(bundle: Bundle) -> None:
    """edges.test.ts:82; m09d-records.test.ts:50 (a product file that only mentions a verdict)."""
    for path in (SPEC, "src/verdict_report.py", "docs/verdicts.md"):
        assert decide(bundle, FakeState(), "write", {"path": path}) == Allow()


def test_reads_are_not_judged(bundle: Bundle) -> None:
    """round7.test.ts:111."""
    assert decide(bundle, FROZEN, "read", {"path": SPEC}) == Allow()
    assert decide(bundle, FROZEN, "read", {"path": ".harness/changes/CHG-0001/plan.json"}) == Allow()


def test_an_unreadable_freeze_record_stops_every_write_not_reads(bundle: Bundle) -> None:
    """m04c.test.ts:255, m04d.test.ts:106, segments.test.ts:194, m04c-review1.test.ts:175."""
    state = FakeState(unreadable="CHG-0001's spec-freeze.json cannot be read")
    decision = decide(bundle, state, "write", {"path": "src/a.py"})
    assert rule_of(decision) == "fail-closed"
    assert isinstance(decision, Deny) and "spec-freeze.json cannot be read" in decision.reason
    assert decide(bundle, state, "read", {"path": "src/a.py"}) == Allow()


def test_a_frozen_file_is_not_written_through_the_shell_or_committed(bundle: Bundle) -> None:
    """Ours: the shell's known write targets and the typed commit's paths are writes too (round7.test.ts:111's
    'every write-capable tool'). A `cp` target is not known; the ledger records it."""
    assert rule_of(decide(bundle, FROZEN, "shell", {"command": f"mvn test > {SPEC}"})) == "spec-integrity"
    assert rule_of(decide(bundle, FROZEN, "commit", {"paths": [SPEC], "message": "m"})) == "spec-integrity"
    assert decide(bundle, FROZEN, "shell", {"command": "mvn test > target/test.log"}) == Allow()


# --- spec-integrity: .harness/ is sdlc_state's alone (D-39) ---------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        ".harness/changes/CHG-0001/verdicts/N01-critic.json",  # m04d.test.ts:92
        ".harness/changes/CHG-0001/spec-freeze.json",  # m04d.test.ts:92
        ".harness/changes/CHG-0001/plan.json",  # m04d.test.ts:92
        ".harness/changes/CHG-0001/history/1.json",  # round8.test.ts:144
        ".harness/changes/CHG-0002/spec-freeze.json",  # segments.test.ts:216: a new change's record
        ".harness/re/inventory.json",  # m11c-review2.test.ts:33
        ".harness/changes/CHG-0001/evidence/citations/report.json",  # m11c-review2.test.ts:33, modernise:149
        ".harness/changes/CHG-0001/evidence/delivery-report/report.json",  # delivery-report-products.test.ts:27
        "/workspace/.harness",
    ],
)
def test_no_agent_writes_under_harness(bundle: Bundle, path: str) -> None:
    assert rule_of(decide(bundle, FakeState(), "write", {"path": path})) == "spec-integrity"


def test_no_agent_writes_under_harness_through_the_shell_or_a_commit(bundle: Bundle) -> None:
    assert rule_of(decide(bundle, FakeState(), "shell", {"command": "mvn test > .harness/x.log"})) == "spec-integrity"
    assert rule_of(decide(bundle, FakeState(), "commit", {"paths": [".harness/x"], "message": "m"})) == "spec-integrity"


# --- symlinks (owner 2026-12-22: the runtime's resolver; a resolution error denies) --------------------------------


def test_a_link_is_judged_where_it_points_and_where_it_sits(bundle: Bundle) -> None:
    """m04c-review1.test.ts:152, m04c-review2.test.ts:92, review.test.ts:134 (the case-variant half is n/a: Linux)."""
    to_spec = FakeState(frozen_files={SPEC: "CHG-0001"}, links={"/workspace/docs/link.md": f"/workspace/{SPEC}"})
    assert rule_of(decide(bundle, to_spec, "write", {"path": "docs/link.md"})) == "spec-integrity"
    to_plan = FakeState(links={"/workspace/notes.json": "/workspace/.harness/changes/CHG-0001/plan.json"})
    assert rule_of(decide(bundle, to_plan, "edit", {"path": "notes.json"})) == "spec-integrity"
    via_directory = FakeState(links={"/workspace/d": "/workspace/.harness"})
    assert rule_of(decide(bundle, via_directory, "write", {"path": "d/plan.json"})) == "spec-integrity"


def test_a_file_tool_path_that_leads_outside_the_worktree_denies(bundle: Bundle) -> None:
    """checkout-scope: m04c-review1.test.ts:152 (a link outside the checkout is judged by the file it points at)."""
    outside = FakeState(links={"/workspace/docs/out.md": None, "/workspace/up": None})
    assert rule_of(decide(bundle, outside, "read", {"path": "docs/out.md"})) == "checkout-scope"
    assert rule_of(decide(bundle, outside, "write", {"path": "up/x"})) == "checkout-scope"
    assert decide(bundle, outside, "read", {"path": "docs/in.md"}) == Allow()


def test_a_path_that_cannot_be_resolved_denies(bundle: Bundle) -> None:
    decision = decide(bundle, FakeState(broken_links=True), "read", {"path": "a"})
    assert rule_of(decision) == "fail-closed"


# --- security review of d2f0c5a ---------------------------------------------------------------------------------------


def test_a_path_reaches_the_resolver_as_written_so_dotdot_follows_its_links(bundle: Bundle) -> None:
    """`l/../C2/plan.json` with `l` a link into `.harness/changes/C`: only the resolver knows where `..` lands."""
    state = FakeState(links={"/workspace/l/../C2/plan.json": "/workspace/.harness/changes/C2/plan.json"})
    assert rule_of(decide(bundle, state, "write", {"path": "l/../C2/plan.json"})) == "spec-integrity"


@pytest.mark.parametrize(
    "commits",
    [{SPEC: "x"}, {".harness/changes/CHG-0001/plan.json": "x"}],
)
def test_a_commit_is_judged_by_the_files_it_records(bundle: Bundle, commits: Mapping[str, str]) -> None:
    """A commit of `.` or of a directory records the frozen files and `.harness/` without naming them."""
    state = FakeState(frozen_files={SPEC: "CHG-0001"}, commits=commits)
    for paths in (["."], ["docs"]):
        assert rule_of(decide(bundle, state, "commit", {"paths": paths, "message": "m"})) == "spec-integrity"
    clean = FakeState(frozen_files={SPEC: "CHG-0001"}, commits={"src/A.java": "x"})
    assert decide(bundle, clean, "commit", {"paths": ["."], "message": "m"}) == Allow()


@pytest.mark.parametrize("path", ["*.md", ":(glob)docs/**", ":/docs", "src/../docs", "docs/[ab].md"])
def test_a_commit_path_the_rules_cannot_read_literally_denies(bundle: Bundle, path: str) -> None:
    assert rule_of(decide(bundle, FakeState(), "commit", {"paths": [path], "message": "m"})) == "spec-integrity"


def test_a_commit_path_that_leads_outside_the_worktree_denies(bundle: Bundle) -> None:
    state = FakeState(links={"/workspace/out": None})
    assert rule_of(decide(bundle, state, "commit", {"paths": ["out/x"], "message": "m"})) == "checkout-scope"


# --- deny-secrets (SDD §9.3: written content, a commit, a memory write, a web call's URL or query) -----------------


@pytest.mark.parametrize("tool", ["write", "edit"])
def test_written_content_holding_a_secret_denies_never_quoting_it(bundle: Bundle, tool: str) -> None:
    """guards.test.ts:102, bedrock-keys.test.ts:31, segments.test.ts:171, secmed.test.ts:94."""
    decision = decide(bundle, FakeState(), tool, {"path": ".env", "content": f"ANTHROPIC_API_KEY={SECRET}\n"})
    assert rule_of(decision) == "deny-secrets"
    assert isinstance(decision, Deny) and SECRET not in decision.reason and "an Anthropic API key" in decision.reason
    assert decide(bundle, FakeState(), tool, {"path": "a.py", "content": "k = os.environ['API_KEY']\n"}) == Allow()


@pytest.mark.parametrize("content", [None, 3, ["x"]])
def test_a_write_without_string_content_denies(bundle: Bundle, content: object) -> None:
    """Ours: the engine reads `content`; an adapter that names it otherwise must not skip the scan."""
    arguments: dict[str, object] = {"path": "a.py"} if content is None else {"path": "a.py", "content": content}
    engine = PolicyEngine(bundle, sink=MemorySink(), rules=rules.RULES, state=lambda r: FakeState())
    assert rule_of(engine.decide(Call("write", arguments), JAVA)) == "fail-closed"


def test_a_commit_that_records_or_says_a_secret_denies(bundle: Bundle) -> None:
    """Ours (SDD §9.3): the files a commit records, and its message, which reaches GitHub."""
    leaky = FakeState(commits={"src/a.py": f"KEY = '{SECRET}'\n"})
    assert rule_of(decide(bundle, leaky, "commit", {"paths": ["src"], "message": "m"})) == "deny-secrets"
    said = decide(bundle, FakeState(), "commit", {"paths": ["src/a.py"], "message": f"rotate {SECRET}"})
    assert rule_of(said) == "deny-secrets"
    assert isinstance(said, Deny) and SECRET not in said.reason
    assert decide(bundle, FakeState(), "commit", {"paths": ["src/a.py"], "message": "feat: x"}) == Allow()


def test_a_web_call_carrying_a_secret_in_its_url_denies(bundle: Bundle) -> None:
    """Ours (SDD §9.3, §9.6): an injected agent could leak a key through a URL."""
    url = f"https://example.com/search?q={SECRET}"
    assert rule_of(decide(bundle, FakeState(), "web_fetch", {"url": url})) == "deny-secrets"
    assert decide(bundle, FakeState(), "web_fetch", {"url": "https://example.com/docs?q=cedar"}) == Allow()


def test_a_memory_write_is_judged_by_deny_secrets_and_recorded_by_its_hash(bundle: Bundle) -> None:
    """SDD §8: our store sends every write through the engine; a deny drops the entry; the record keeps its SHA-256,
    never its content."""
    sink = MemorySink()
    engine = PolicyEngine(bundle, sink=sink, rules=rules.RULES, state=lambda r: FakeState())
    leaked = f"the gateway key is {SECRET}"
    decision = engine.decide_memory_write(leaked, JAVA)
    assert rule_of(decision) == "deny-secrets"
    assert isinstance(decision, Deny) and SECRET not in decision.reason
    assert engine.decide_memory_write("the build uses Maven 3.9", JAVA) == Allow()
    denied, allowed = sink.records
    assert (denied.tool, denied.decision, denied.step, denied.rule) == ("memory_write", "deny", "rules", "deny-secrets")
    assert denied.arguments_sha256 == hashlib.sha256(leaked.encode()).hexdigest()
    assert (allowed.decision, allowed.rule) == ("allow", "")
    assert SECRET not in repr(sink.records)


def test_a_memory_write_fails_closed_without_a_bundle_or_for_an_unknown_agent(bundle: Bundle) -> None:
    unknown = replace(JAVA, agent="sdlc-core/not-an-agent")
    assert rule_of(PolicyEngine(bundle, sink=MemorySink()).decide_memory_write("x", unknown)) == "fail-closed"
    assert rule_of(PolicyEngine(None, sink=MemorySink()).decide_memory_write("x", JAVA)) == "fail-closed"
