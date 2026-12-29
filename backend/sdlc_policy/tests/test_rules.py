"""The stateful rules (SDD §9.3) through the engine, with a fake run state. Each case names the sdlc-harness `21adf8c`
`packages/hooks-runtime/test` case it ports (`file:line`)."""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import pytest
from sdlc_policy import rules, shell
from sdlc_policy.audit import MemorySink
from sdlc_policy.compile import Bundle, compile_bundle
from sdlc_policy.engine import Allow, Block, Call, Deny, Finish, PolicyEngine, Resume, Run, View
from sdlc_policy.state import Branches, Limit, Node, Spend

REPO = Path(__file__).resolve().parents[3]
SQUAD_SCOPE = {
    "atlassian": {"projects": ["ACC"], "confluenceSpaces": ["DOCS"]},
    "github": {"repos": ["shop/payments-api"]},  # as RepoState.scope qualifies it from platform.yaml
    "aws": {"accounts": ["111111111111"]},
    "azure": {"subscriptions": ["sub-dev"]},
}
NODE_BRANCH = "feature/CHG-0001-x--N01"
RUNNING = Node("running", "java-engineer", NODE_BRANCH, live=True)  # plan.json names the bare agent (sdlc_state)
SPEC = "docs/specs/CHG-0001/sdd.md"


@dataclass
class FakeState:
    frozen_files: Mapping[str, str] = field(default_factory=dict)
    links: Mapping[str, str | None] = field(default_factory=dict)  # a sandbox path → where it leads (None: outside)
    unreadable: str = ""
    broken_links: bool = False
    commits: Mapping[str, str] | None = None  # what a commit records (file → text it adds); default: the named paths
    head: str | None = NODE_BRANCH
    protected: tuple[str, ...] = ("main", "develop", "release/*")
    state_branches: tuple[str, ...] = ("harness-state",)
    nodes: Mapping[str, Node] | None = field(default_factory=lambda: {"N01": RUNNING})  # None: the plan is unreadable
    squad_scope: Mapping[str, Mapping[str, Sequence[str]]] | None = field(default_factory=lambda: SQUAD_SCOPE)
    tallies: Sequence[Spend] | None = ()  # None: the tally cannot be read
    node_statuses: Mapping[str, str] | None = field(default_factory=dict)  # None: the plan cannot be read
    plan_state: str = "active"
    verdicts: frozenset[str] | None = frozenset()  # the runs a verdict of the change names; None: unreadable
    counts: Sequence[Limit] | None = ()  # the run's counts against its limits; None: they cannot be read
    ahead: int | None = 0  # the commits on the branch origin lacks; None: they cannot be counted

    def resolve(self, path: str) -> str | None:
        if self.broken_links:
            raise ValueError("/workspace/a leads through links too deep to follow")
        return self.links.get(path, path)

    def committed(self, paths: Sequence[str]) -> Mapping[str, str]:
        return {path: "" for path in paths} if self.commits is None else self.commits

    def branch(self) -> str | None:
        return self.head

    def branches(self) -> Branches:
        return Branches(self.protected, self.state_branches)

    def statuses(self) -> Mapping[str, str]:
        if self.node_statuses is None:
            raise ValueError("the plan cannot be read")
        return self.node_statuses

    def plan_status(self) -> str:
        return self.plan_state

    def verdict_runs(self) -> frozenset[str]:
        if self.verdicts is None:
            raise ValueError("the verdicts cannot be read")
        return self.verdicts

    def unpushed(self) -> int:
        if self.ahead is None:
            raise ValueError("refs/harness/pushed cannot be read")
        return self.ahead

    def spend(self) -> Sequence[Spend]:
        if self.tallies is None:
            raise ValueError("the spend tally cannot be read")
        return self.tallies

    def limits(self) -> Sequence[Limit]:
        if self.counts is None:
            raise ValueError("the run's counts cannot be read")
        return self.counts

    def scope(self) -> Mapping[str, Mapping[str, Sequence[str]]]:
        if self.squad_scope is None:
            raise ValueError("the squad file cannot be read")
        return self.squad_scope

    def node(self, node_id: str) -> Node | None:
        if self.nodes is None:
            raise ValueError("the plan cannot be read")
        return self.nodes.get(node_id)

    def frozen(self) -> Mapping[str, str]:
        if self.unreadable:
            raise ValueError(self.unreadable)
        return self.frozen_files


@pytest.fixture(scope="module")
def bundle() -> Bundle:
    return compile_bundle(REPO)


def decide(bundle: Bundle, state: FakeState, tool: str, arguments: Mapping[str, object], **run: str) -> object:
    engine = PolicyEngine(bundle, sink=MemorySink(), rules=rules.RULES, state=lambda r: state)
    if tool in ("write", "edit"):
        arguments = {**written(tool, "x = 1\n"), **arguments}
    return engine.decide(Call(tool, arguments), replace(JAVA, **run))


def written(tool: str, text: str) -> dict[str, str]:
    """The text a file tool writes, as Strands' vended tools take it: write's `content`, edit's `new_str`."""
    return {"content": text} if tool == "write" else {"old_str": "x", "new_str": text}


def rule_of(decision: object) -> str:
    assert isinstance(decision, Deny), decision
    return decision.rule


FROZEN = FakeState(frozen_files={SPEC: "CHG-0001"})
JAVA = Run("run-1", "sdlc-backend/java-engineer", "core", "lite", NODE_BRANCH, "", "CHG-0001", "N01")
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
        ".harness/re/rules/candidates.json",  # m11c-review2.test.ts:47: the CLI's product, whatever an agent declares
        ".harness/changes/CHG-0001/evidence/characterisation/N12-x.legacy/stamp.json",  # modernise-agents.test.ts:149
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
    """checkout-scope: m04c-review1.test.ts:152 (a link outside the checkout is judged by the file it points at);
    checkout-scope.test.ts:152 (a link to a file or a directory outside)."""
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
    decision = decide(bundle, FakeState(), tool, {"path": ".env", **written(tool, f"ANTHROPIC_API_KEY={SECRET}\n")})
    assert rule_of(decision) == "deny-secrets"
    assert isinstance(decision, Deny) and SECRET not in decision.reason and "an Anthropic API key" in decision.reason
    assert (
        decide(bundle, FakeState(), tool, {"path": "a.py", **written(tool, "k = os.environ['API_KEY']\n")}) == Allow()
    )


def test_an_edit_is_read_by_the_text_it_puts_in(bundle: Bundle) -> None:
    """checkout-scope.test.ts:72 (an ordinary edit passes): Strands' edit takes path, old_str and new_str; the secret
    would be in new_str. Text the edit leaves in the file is the commit's to scan (whole text, above)."""
    plain = {"path": "/workspace/src/a.ts", "old_str": "a", "new_str": "b"}
    assert decide(bundle, FakeState(), "edit", plain) == Allow()
    removing = {"path": "src/a.ts", "old_str": f"k = '{SECRET}'", "new_str": "k = env('K')"}
    assert decide(bundle, FakeState(), "edit", removing) == Allow()
    assert rule_of(decide(bundle, FakeState(), "edit", {**plain, "new_str": SECRET})) == "deny-secrets"
    engine = PolicyEngine(bundle, sink=MemorySink(), rules=rules.RULES, state=lambda r: FakeState())
    no_new_text = Call("edit", {"path": "src/a.ts", "old_str": "a"})  # past the helper, which fills new_str in
    assert rule_of(engine.decide(no_new_text, JAVA)) == "fail-closed"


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


def test_a_percent_encoded_secret_in_a_web_url_denies(bundle: Bundle) -> None:
    """Security review, 2026-12-23: the fetcher decodes percent-encoding, so the rule reads the decoded URL too."""
    once = "".join(f"%{ord(char):02X}" for char in SECRET)
    twice = once.replace("%", "%25")
    for url in (f"https://example.com/{once}", f"https://example.com/s?q={once}", f"https://example.com/s?q={twice}"):
        assert rule_of(decide(bundle, FakeState(), "web_fetch", {"url": url})) == "deny-secrets", url
    assert decide(bundle, FakeState(), "web_fetch", {"url": "https://example.com/a%20b?q=x%2By"}) == Allow()


def test_every_decoding_layer_of_a_web_url_is_scanned(bundle: Bundle) -> None:
    """Security review of b3d2728: `+` is part of an AWS secret key, and a decoder that reads it as a space would
    hide the key, so each layer is read with `+` kept as well as with `+` as a space."""
    key = "Ab12Cd34Ef56Gh78Ij90Kl12Mn34Op56Qr78St+u"  # 40 characters of the shape; not a real key
    encoded_plus = key.replace("+", "%2B")
    plus_and_slash = key[:20] + "%2F" + key[21:]  # a literal + with an encoded /
    for value in (encoded_plus, plus_and_slash, encoded_plus.replace("%", "%25")):
        url = f"https://example.com/s?aws_secret_access_key={value}"
        assert rule_of(decide(bundle, FakeState(), "web_fetch", {"url": url})) == "deny-secrets", url
    # form encoding: `+` is a space before the key's %2B is decoded (security review of 7e33bb4)
    for form in (
        f"aws_secret_access_key+%3D+{encoded_plus}",
        f"aws_secret_access_key+%253D+{encoded_plus.replace('%', '%25')}",
    ):
        url = f"https://example.com/s?q={form}"
        assert rule_of(decide(bundle, FakeState(), "web_fetch", {"url": url})) == "deny-secrets", url


def test_a_web_url_encoded_past_the_bound_denies(bundle: Bundle) -> None:
    url = "https://example.com/" + "%" + "25" * 4 + "41"  # %41 percent-encoded four more times
    assert rule_of(decide(bundle, FakeState(), "web_fetch", {"url": url})) == "web-destination"


# M01 S-16 (SDD §9.6; owner 2026-12-23): a web call names a public host. The egress proxy's web route also refuses
# private destinations by the address it resolves; the worker's web_fetch asks again at each redirect hop.
INTERNAL_URLS = [
    "http://127.0.0.1:8080/",
    "http://localhost/admin",
    "http://169.254.169.254/latest/meta-data/",
    "http://gateway:4000/v1/models",
    "http://key-broker/keys",
    "http://worker/internal",
    "http://egress-proxy:3128/",
    "http://metadata.google.internal/computeMetadata/v1/",
    "http://svc.cluster.local/",
    "http://printer.lan/",
    "http://[::1]/",
    "http://10.0.0.5/",
    "http://127.1/",
    "http://0x7f.0.0.1/",
    "http://2130706433/",
    "http://[::ffff:127.0.0.1]/",
    "http://[::ffff:a9fe:a9fe]/",
    "http://[64:ff9b::a9fe:a9fe]/",
    "http://100.64.0.1/",
    "http://[::127.0.0.1]/",
    "http://[::ffff:0:7f00:1]/",
    "http://8.8.8.8/",  # public, but an IP literal: names only, so no parser differs from the resolver
]


@pytest.mark.parametrize("url", INTERNAL_URLS)
def test_a_web_fetch_of_an_internal_address_or_an_ip_literal_denies(bundle: Bundle, url: str) -> None:
    assert rule_of(decide(bundle, FakeState(), "web_fetch", {"url": url})) == "web-destination"


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/file",
        "file:///etc/passwd",
        "https://user:pass@example.com/",
        "https://example.com/?q=" + "a" * 2048,
        "http:///no-host",
        "https://intranet/",  # a single label is a local name
        "",
        # only canonical ASCII names (security review, 2026-12-23): no look-alike dots, escapes or other characters
        "http://169\u3002254\u3002169\u3002254/",
        "http://127\uff0e0\uff0e0\uff0e1/",
        "http://gateway\uff61internal/",
        "http://127%2e0%2e0%2e1/",
        "http://exa mple.com/",
        "http://ex\\ample.com/",
        "http://b\u00fccher.example/",  # an IDN in Unicode: send its xn-- form
        "http://-bad.example.com/",
        "http://example.123/",
        # the raw URL is what is scanned, so it must be what is parsed: urlsplit drops tab, CR and LF (bpo-43882)
        "http://exa\tmple.com/",
        "http://example.com/a\nb",
        "http://example.com/\r",
        "http://example.com/a b",
        "http://example.com/\x00",
        "http://example.com/\x7f",
        "http://example.com/caf\u00e9",
    ],
)
def test_a_web_fetch_outside_the_url_shape_denies(bundle: Bundle, url: str) -> None:
    assert rule_of(decide(bundle, FakeState(), "web_fetch", {"url": url})) == "web-destination"


def test_a_web_fetch_of_a_public_name_is_allowed(bundle: Bundle) -> None:
    assert decide(bundle, FakeState(), "web_fetch", {"url": "https://docs.example.com/page?q=cedar"}) == Allow()
    assert decide(bundle, FakeState(), "web_fetch", {"url": "http://EXAMPLE.org./a"}) == Allow()
    assert decide(bundle, FakeState(), "web_fetch", {"url": "https://xn--bcher-kva.example/"}) == Allow()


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


# --- deny-default-branch (SDD §9.3: no commit or push on protected or state branches; a writer commits only on its
# node branch; owner 2026-12-22: it may push its own node branch at any level) --------------------------------------

COMMIT = {"paths": ["src/A.java"], "message": "feat: a"}


@pytest.mark.parametrize("tool", ["commit", "push"])
@pytest.mark.parametrize("head", ["main", "develop", "release/1.2", "harness-state"])
def test_no_commit_or_push_on_a_protected_or_state_branch(bundle: Bundle, tool: str, head: str) -> None:
    """guards.test.ts:16, m04d.test.ts:116, scan.test.ts:187, ddb-spawns.test.ts:64, round9.test.ts:126."""
    arguments = COMMIT if tool == "commit" else {}
    assert rule_of(decide(bundle, FakeState(head=head), tool, arguments)) == "deny-default-branch"


def test_the_configured_protected_and_state_branches_are_protected(bundle: Bundle) -> None:
    """guards.test.ts:47, m16-hooks.test.ts:36, :55."""
    state = FakeState(protected=("main", "trunk", "hotfix/*"), state_branches=("harness-state", "team-state"))
    for head in ("trunk", "hotfix/x", "team-state"):
        assert rule_of(decide(bundle, replace(state, head=head), "commit", COMMIT)) == "deny-default-branch"


@pytest.mark.parametrize("tool", ["commit", "push"])
def test_the_running_nodes_own_agent_commits_and_pushes_its_node_branch(bundle: Bundle, tool: str) -> None:
    """m20c-hooks.test.ts:218, segments.test.ts:24, :45, ddb-spawns.test.ts:73; review.test.ts:61 (a branch named
    like a protected one is not protected); m20c-hooks.test.ts:241 is the owner's push answer. segments.test.ts:55, :77:
    the typed push and commit act on the worktree's branch, with no substitution or directory to follow."""
    assert decide(bundle, FakeState(), tool, COMMIT if tool == "commit" else {}) == Allow()
    like_main = FakeState(head="main-fix", nodes={"N01": replace(RUNNING, branch="main-fix")})
    assert decide(bundle, like_main, tool, COMMIT if tool == "commit" else {}) == Allow()
    qualified = FakeState(nodes={"N01": replace(RUNNING, agent="sdlc-backend/java-engineer")})
    assert decide(bundle, qualified, tool, COMMIT if tool == "commit" else {}) == Allow()


@pytest.mark.parametrize(
    ("state", "run"),
    [
        (FakeState(head="feature/CHG-0001-x"), {}),  # m20c-hooks.test.ts:225: the change branch
        (FakeState(head="feature/CHG-0001-x--p2"), {}),  # m20c-hooks.test.ts:777, :923: a phase branch or round
        (FakeState(nodes={"N01": replace(RUNNING, agent="react-engineer")}), {}),  # another node's agent
        (FakeState(nodes={"N01": replace(RUNNING, agent="sdlc-web/java-engineer")}), {}),  # another plugin's agent
        (FakeState(nodes={"N01": replace(RUNNING, status="awaiting-merge")}), {}),  # m20c-hooks.test.ts:296
        (FakeState(nodes={"N01": replace(RUNNING, live=False)}), {}),  # a lease that has ended
        (FakeState(nodes={}), {}),  # a node the plan does not have
        (FakeState(), {"node_id": ""}),  # no node: the orchestrator's state goes through sdlc_state
        (FakeState(head=None), {}),  # a detached HEAD
    ],
)
def test_a_commit_anywhere_but_the_running_nodes_branch_by_its_agent_denies(
    bundle: Bundle, state: FakeState, run: dict[str, str]
) -> None:
    assert rule_of(decide(bundle, state, "commit", COMMIT, **run)) == "deny-default-branch"
    assert rule_of(decide(bundle, state, "push", {}, **run)) == "deny-default-branch"


def test_an_unreadable_plan_denies_a_commit(bundle: Bundle) -> None:
    """m20c-hooks.test.ts:209."""
    assert rule_of(decide(bundle, FakeState(nodes=None), "commit", COMMIT)) == "fail-closed"


def test_a_push_naming_another_branch_denies(bundle: Bundle) -> None:
    """round5.test.ts:83: a refspec is judged by its destination; the typed push names at most its own branch."""
    assert decide(bundle, FakeState(), "push", {"branch": NODE_BRANCH}) == Allow()
    assert rule_of(decide(bundle, FakeState(), "push", {"branch": "main"})) == "deny-default-branch"
    assert rule_of(decide(bundle, FakeState(), "push", {"branch": 3})) == "fail-closed"


# --- deny-agent-approval and deny-direct-merge: GitHub MCP tools by name, on any server (SDD §9.3; D-05) ------------
# Cedar denies these today (no grant, an unregistered server, or forbid/mcp/destructive); the rules keep a later grant
# from opening them, so they are tested as functions.

REVIEW_TOOLS = [
    "pull_request_review_write",
    "create_pending_pull_request_review",
    "submit_pending_pull_request_review",
    "create_and_submit_pull_request_review",
    "delete_pending_pull_request_review",
    "create_pull_request_review",
]
MERGE_TOOLS = [
    "merge_pull_request",
    "create_or_update_file",
    "delete_file",
    "push_files",
    "create_branch",
    "create_repository_ruleset",
]
VIEW = View((), FakeState())


@pytest.mark.parametrize("server", ["github", "github-enterprise", "gh2"])
@pytest.mark.parametrize("tool", REVIEW_TOOLS)
def test_no_agent_writes_a_review_through_any_servers_tool(server: str, tool: str) -> None:
    """m04c.test.ts:32, :97."""
    denied = rules.deny_agent_approval(Call(f"mcp:{server}:{tool}", {}), JAVA, VIEW)
    assert denied is not None and denied.rule == "deny-agent-approval"


@pytest.mark.parametrize("server", ["github", "github-enterprise"])
@pytest.mark.parametrize("tool", MERGE_TOOLS)
def test_no_agent_merges_or_writes_a_branch_through_any_servers_tool(server: str, tool: str) -> None:
    """m04c.test.ts:162: merge only through merge_request, which verifies the gates first."""
    denied = rules.deny_direct_merge(Call(f"mcp:{server}:{tool}", {}), JAVA, VIEW)
    assert denied is not None and denied.rule == "deny-direct-merge"


@pytest.mark.parametrize(
    "tool",
    [
        "mcp:github:get_issue",
        "mcp:github:get_pull_request_reviews",
        "mcp:github:get_file_contents",
        "mcp:github:list_branches",
        "mcp:github:merge_pull_request_status",  # a name that merely starts like one
        "read",
        "merge_request",  # the typed merge (gates verified)
        "pr_comment",
    ],
)
def test_reads_and_the_typed_tools_pass_both_rules(tool: str) -> None:
    """m04c.test.ts:75, :185."""
    call = Call(tool, {"path": "src/A.java"})
    assert rules.deny_agent_approval(call, JAVA, VIEW) is None
    assert rules.deny_direct_merge(call, JAVA, VIEW) is None


def test_both_rules_run_in_the_engine() -> None:
    assert rules.deny_agent_approval in rules.RULES and rules.deny_direct_merge in rules.RULES


# --- mcp-allowlist: tool arguments within the squad's mcpScope (SDD §9.3; REQ-MCP-002) ------------------------------
# Cedar grants the tools; this rule reads the scope values a call names, as sdlc-harness's SCOPE_KEYS did.

SCOPES = {
    "atlassian": ("projects", "confluenceSpaces"),
    "github": ("repos",),
    "aws": ("accounts",),
    "azure": ("subscriptions",),
}


def scoped(tool: str, arguments: Mapping[str, object], state: FakeState | None = None) -> Deny | None:
    view = View((), FakeState() if state is None else state, SCOPES)
    return rules.mcp_allowlist(Call(tool, arguments), JAVA, view)


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("mcp:atlassian:getJiraIssue", {"issueIdOrKey": "ACC-12"}),
        ("mcp:atlassian:getJiraIssue", {"issueKey": "ACC-7", "fields": {"summary": "x"}}),
        ("mcp:atlassian:getJiraIssue", {"projectKey": "ACC"}),
        ("mcp:atlassian:getJiraIssue", {"issueKey": "acc-1"}),  # Jira keys ignore case
        ("mcp:atlassian:searchJiraIssuesUsingJql", {"cloudId": "c", "jql": "project = OTHER"}),  # JQL: residual
        ("mcp:atlassian:getConfluencePage", {"projectKey": "ACC", "spaceKey": "DOCS"}),  # policy.test.ts:93
        ("mcp:github:get_issue", {"owner": "shop", "repo": "payments-api"}),
        ("mcp:github:get_issue", {"owner": "SHOP", "repo": "Payments-API"}),  # GitHub names ignore case
        ("mcp:github:get_file_contents", {"repo": "shop/payments-api", "path": "README.md"}),
        ("mcp:github:get_issue", {"owner": "shop", "repo": "shop/payments-api"}),
        ("mcp:aws:call_aws", {"cli_command": "aws s3 ls", "accountId": "111111111111"}),
        ("mcp:aws:call_aws", {"accountId": 111111111111}),
        ("mcp:azure:list_groups", {"subscription": "SUB-DEV"}),
        ("mcp:atlassian:getJiraIssue", {}),  # names no scope value
        ("mcp:atlassian:addCommentToJiraIssue", {"issueIdOrKey": ["ACC-1", "acc-2"], "body": "x", "notify": True}),
        ("mcp:atlassian:getJiraIssue", {"projectKey": "ACC", "weight": 1.5, "x": None}),  # other values are not read
    ],
)
def test_values_inside_the_squads_scope_pass(tool: str, arguments: Mapping[str, object]) -> None:
    """mcp-allowlist.test.ts:149, :190; policy.test.ts:93."""
    assert scoped(tool, arguments) is None


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("mcp:atlassian:getJiraIssue", {"issueIdOrKey": "OTHER-3"}),
        ("mcp:atlassian:getJiraIssue", {"projectKey": "OTH"}),
        ("mcp:atlassian:getJiraIssue", {"issueIdOrKey": "10023"}),  # a numeric id cannot be mapped
        ("mcp:atlassian:addCommentToJiraIssue", {"issueIdOrKey": ["ACC-1", "OPS-2"]}),
        ("mcp:atlassian:getConfluencePage", {"spaceId": "98765"}),  # policy.test.ts:93
        ("mcp:github:get_issue", {"owner": "shop", "repo": "secrets"}),
        # security review: a repository is judged by its owner too
        ("mcp:github:create_issue", {"owner": "anyone", "repo": "payments-api", "title": "x"}),
        ("mcp:github:create_issue", {"repo": "anyone/payments-api"}),
        ("mcp:github:get_issue", {"repo": "payments-api"}),  # no owner
        ("mcp:github:get_issue", {"owner": 3, "repo": "payments-api"}),
        ("mcp:github:get_issue", {"owner": "anyone", "repo": "shop/payments-api"}),  # owners that disagree
        ("mcp:github:get_issue", {"owner": "shop", "repo": "shop/payments-api/x"}),
        ("mcp:github:get_issue", {"owner": "shop", "repo": 7}),
        # critic (5b review): an owner that is no string denies even when the repo names one
        ("mcp:github:get_issue", {"owner": 3, "repo": "shop/payments-api"}),
        ("mcp:github:get_issue", {"owner": {"login": "anyone"}, "repo": "shop/payments-api"}),
        # critic F-6: a scope key holding what no scope value is
        ("mcp:aws:call_aws", {"accountId": 111111111111.0}),
        ("mcp:atlassian:getJiraIssue", {"projectKey": True}),
        ("mcp:atlassian:getJiraIssue", {"projectKey": None}),
        # security review: a mapping where a scope value goes is not walked past its key
        ("mcp:atlassian:createJiraIssue", {"fields": {"project": {"key": "OTHER"}, "summary": "x"}}),
        ("mcp:atlassian:createJiraIssue", {"fields": {"project": {"key": "ACC"}}}),  # unmappable, so it denies too
        ("mcp:atlassian:getJiraIssue", {"projectKeys": [{"key": "OTHER"}]}),
        ("mcp:aws:call_aws", {"account": {"id": "999999999999"}}),
        ("mcp:aws:call_aws", {"cli_command": "aws s3 ls", "accountId": "999999999999"}),
        ("mcp:aws:call_aws", {"cli_command": "aws iam get-role --role-arn arn:aws:iam::999999999999:role/x"}),
        ("mcp:aws:call_aws", {"accountId": "1234"}),  # policy.test.ts:93: not an account id
        ("mcp:azure:list_groups", {"subscription": "sub-prod"}),
        ("mcp:atlassian:getJiraIssue", {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {"projectKey": "ACC"}}}}}}}}}),
    ],
)
def test_a_value_outside_the_squads_scope_or_unmappable_denies(tool: str, arguments: Mapping[str, object]) -> None:
    """mcp-allowlist.test.ts:167; c3b-run-grants.test.ts:472; past the depth bound denies (upstream stopped reading)."""
    denied = scoped(tool, arguments)
    assert denied is not None and denied.rule == "mcp-allowlist" and "scope" in denied.reason


def test_a_live_re_freeze_draft_claim_counts_as_running_for_its_agents_commit(bundle: Bundle) -> None:
    """m20c-hooks.test.ts:731: the spec node stays complete while its draft run holds a live claim on `-s<n>`."""
    draft_branch = "feature/CHG-0001-x--N01-s1"
    draft = Node("complete", "java-engineer", draft_branch, live=True, draft=True)
    assert decide(bundle, FakeState(head=draft_branch, nodes={"N01": draft}), "commit", COMMIT) == Allow()
    for node in (replace(draft, live=False), replace(draft, draft=False)):
        denied = decide(bundle, FakeState(head=draft_branch, nodes={"N01": node}), "commit", COMMIT)
        assert rule_of(denied) == "deny-default-branch"


def test_a_commit_message_and_pr_text_are_data(bundle: Bundle) -> None:
    """segments.test.ts:33, :67: a commit message saying push or main, and PR text saying merge, are no git write."""
    message = {"paths": ["src/A.java"], "message": "fix: 'git push origin main' && gh pr merge"}
    assert decide(bundle, FakeState(), "commit", message) == Allow()
    for tool in ("pr_open", "pr_comment", "pr_edit"):
        call = Call(tool, {"title": "merge main", "body": "gh pr merge --admin; approve"})
        assert rules.deny_direct_merge(call, JAVA, VIEW) is None and rules.deny_agent_approval(call, JAVA, VIEW) is None


def test_an_unreadable_squad_denies_scoped_servers_only() -> None:
    """mcp-allowlist.test.ts:218; m16-hooks.test.ts:164, :251; policy.test.ts:52."""
    with pytest.raises(ValueError, match="squad"):
        scoped("mcp:atlassian:getJiraIssue", {"issueIdOrKey": "ACC-3"}, FakeState(squad_scope=None))
    assert scoped("mcp:code-intel:search_symbols", {"query": "x"}, FakeState(squad_scope=None)) is None


def test_a_server_or_dimension_the_squad_does_not_narrow_is_not_narrowed() -> None:
    """mcp-allowlist.test.ts:231; m16-hooks.test.ts:276."""
    assert scoped("mcp:atlassian:getJiraIssue", {"issueIdOrKey": "ANY-1"}, FakeState(squad_scope={})) is None
    only_spaces = FakeState(squad_scope={"atlassian": {"confluenceSpaces": ["DOCS"]}})
    assert scoped("mcp:atlassian:getJiraIssue", {"issueIdOrKey": "ANY-1"}, only_spaces) is None


def test_an_empty_scope_narrows_to_nothing() -> None:
    """mcp-allowlist.test.ts:200: a narrowing applies."""
    none = FakeState(squad_scope={"atlassian": {"projects": []}})
    assert scoped("mcp:atlassian:getJiraIssue", {"issueIdOrKey": "ACC-3"}, none) is not None


def test_calls_that_are_not_mcp_pass_and_the_rule_runs_in_the_engine() -> None:
    """mcp-allowlist.test.ts:108."""
    assert scoped("read", {"path": "src/A.java", "projectKey": "OTHER"}) is None
    assert rules.mcp_allowlist in rules.RULES


# --- cost-guard: at the run or plan budget, only read and state tools (SDD §6.7, §9.3; owner 2026-12-22) ------------

AT_BUDGET = FakeState(tallies=(Spend("run", 10.0, 10.0),))


def guarded(tool: str, arguments: Mapping[str, object], state: FakeState = AT_BUDGET) -> Deny | None:
    call = Call(tool, arguments)
    segments = tuple(shell.split(str(arguments["command"]))) if tool == "shell" else ()
    return rules.cost_guard(call, JAVA, View(segments, state))


READS_AND_STATE: list[tuple[str, Mapping[str, object]]] = [
    ("read", {"path": "src/A.java"}),
    ("retrieve_context", {"text": "x"}),
    ("search_memory", {"query": "x"}),
    ("record_verdict", {"verdict": "pass"}),
    ("record_gate", {}),
    ("plan_status", {}),
    ("plan_next", {}),
    ("evidence_attach", {"kind": "test-report"}),
    ("shell", {"command": "git status"}),
    ("shell", {"command": "git log --oneline -3 && git diff HEAD~1"}),
    ("shell", {"command": "git show HEAD:src/A.java | grep -n x"}),
    ("shell", {"command": "grep -rn TODO src; find src -name '*.java'; ls -la src"}),
]


@pytest.mark.parametrize(("tool", "arguments"), READS_AND_STATE)
def test_reads_and_state_tools_pass_at_the_budget(tool: str, arguments: Mapping[str, object]) -> None:
    """m04f.test.ts:138: reads, harness state tools and the owner's shell reads; upstream denied even git status."""
    assert guarded(tool, arguments) is None


NOT_READS: list[tuple[str, Mapping[str, object]]] = [
    ("write", {"path": "src/A.java", "content": "x"}),
    ("edit", {"path": "src/A.java"}),
    ("commit", {"paths": ["src/A.java"], "message": "x"}),
    ("push", {}),
    ("web_fetch", {"url": "https://example.com"}),
    ("subagent", {}),
    ("programmatic_tool_caller", {}),
    ("mcp:code-intel:search_symbols", {}),
    ("shell", {"command": "mvn test"}),
    ("shell", {"command": "git status && mvn test"}),
    ("shell", {"command": "git log > out.txt"}),
    ("shell", {"command": "git"}),
    ("shell", {"command": "git checkout x"}),
]


@pytest.mark.parametrize(("tool", "arguments"), NOT_READS)
def test_everything_else_denies_at_the_budget(tool: str, arguments: Mapping[str, object]) -> None:
    """m04f.test.ts:138; m05e.test.ts:138, worktree-sessions.test.ts:143 (every run of the change binds)."""
    denied = guarded(tool, arguments)
    assert denied is not None and denied.rule == "cost-guard"
    assert "budget" in denied.reason and "record" in denied.reason


@pytest.mark.parametrize(
    "tallies",
    [
        (),  # nothing recorded: nothing denies (owner 2026-12-22)
        (Spend("run", 9.99, 10.0),),
        (Spend("run", 50.0, None),),  # no budget
        (Spend("run", 1.0, 10.0), Spend("plan", 99.0, 100.0)),
    ],
)
def test_under_the_budget_or_without_one_nothing_denies(tallies: Sequence[Spend]) -> None:
    """m04f.test.ts:159."""
    assert guarded("write", {"path": "src/A.java"}, FakeState(tallies=tallies)) is None


def test_the_plan_budget_binds_too() -> None:
    state = FakeState(tallies=(Spend("run", 1.0, 10.0), Spend("plan", 100.0, 100.0)))
    denied = guarded("write", {"path": "src/A.java"}, state)
    assert denied is not None and "plan" in denied.reason


def test_a_tally_that_cannot_be_read_fails_closed(bundle: Bundle) -> None:
    assert rule_of(decide(bundle, FakeState(tallies=None), "write", {"path": "src/A.java"})) == "fail-closed"
    assert decide(bundle, FakeState(tallies=None), "read", {"path": "src/A.java"}) == Allow()
    assert rules.cost_guard in rules.RULES


# --- limit-guard: past a turn or tool-call limit, only read and state tools (SDD §6.7, D-56, REQ-RUN-017) ------------

PAST_TURNS = FakeState(counts=(Limit("turn", 151, 150), Limit("tool-call", 40, 500)))


def limited(tool: str, arguments: Mapping[str, object], state: FakeState = PAST_TURNS) -> Deny | None:
    call = Call(tool, arguments)
    segments = tuple(shell.split(str(arguments["command"]))) if tool == "shell" else ()
    return rules.limit_guard(call, JAVA, View(segments, state))


@pytest.mark.parametrize(("tool", "arguments"), READS_AND_STATE)
def test_reads_and_state_tools_pass_past_a_limit(tool: str, arguments: Mapping[str, object]) -> None:
    """The one last model call may record where the run stopped (D-56): the same tools as at the budget."""
    assert limited(tool, arguments) is None


@pytest.mark.parametrize(("tool", "arguments"), NOT_READS)
def test_everything_else_denies_past_a_limit(tool: str, arguments: Mapping[str, object]) -> None:
    denied = limited(tool, arguments)
    assert denied is not None and denied.rule == "limit-guard"
    assert "turn limit (151 of 150)" in denied.reason and "record where you stopped" in denied.reason


@pytest.mark.parametrize(
    "counts",
    [
        (),  # none kept: nothing denies
        (Limit("turn", 150, 150), Limit("tool-call", 500, 500)),  # at a limit, not past it: the last call's own count
        (Limit("turn", 1, 150),),
    ],
)
def test_at_or_under_a_limit_nothing_denies(counts: Sequence[Limit]) -> None:
    assert limited("write", {"path": "src/A.java"}, FakeState(counts=counts)) is None


def test_past_the_tool_call_limit_denies_too() -> None:
    denied = limited("write", {"path": "src/A.java"}, FakeState(counts=(Limit("tool-call", 501, 500),)))
    assert denied is not None and "tool-call limit (501 of 500)" in denied.reason


def test_counts_that_cannot_be_read_fail_closed(bundle: Bundle) -> None:
    assert rule_of(decide(bundle, FakeState(counts=None), "write", {"path": "src/A.java"})) == "fail-closed"
    assert decide(bundle, FakeState(counts=None), "read", {"path": "src/A.java"}) == Allow()
    assert rules.limit_guard in rules.RULES


# --- typed arguments: each agent's narrowings of its typed tools, and gate ownership (owner 2026-12-22; REQ-POL-003) --


def as_agent(bundle: Bundle, agent: str, tool: str, arguments: Mapping[str, object]) -> object:
    return decide(bundle, FakeState(), tool, arguments, agent=agent, node_id="")


QA, CRITIC, ORCHESTRATOR = "sdlc-quality/backend-qa", "sdlc-core/critic", "sdlc-core/orchestrator"


@pytest.mark.parametrize(
    ("agent", "arguments"),
    [
        (QA, {"node": "n1", "gate": "tests-red-first"}),  # allowlist.test.ts:199
        (CRITIC, {"node": "n2", "gate": "critic-verdict", "input": "{}"}),  # :199, :214
        (ORCHESTRATOR, {"node": "n0", "gate": "clarified"}),  # :261
        (ORCHESTRATOR, {"node": "f1", "gate": "spec-approved", "human": True, "ref": "https://x.invalid/r/1"}),
        (ORCHESTRATOR, {"node": "f1", "gate": "spec-approved", "human": True, "pr": 8}),
    ],
)
def test_an_agent_records_the_gates_it_produces(bundle: Bundle, agent: str, arguments: Mapping[str, object]) -> None:
    """allowlist.test.ts:199, :214, :261: the critic's own gate; the orchestrator's clarified and a person's verdict."""
    assert as_agent(bundle, agent, "record_gate", arguments) == Allow()


@pytest.mark.parametrize(
    ("agent", "arguments"),
    [
        (QA, {"node": "n1", "gate": "critic-verdict"}),  # allowlist.test.ts:237
        (QA, {"node": "n1", "gate": ["tests-red-first", "critic-verdict"]}),
        (QA, {"node": "n1", "gate": "tests-red-first", "human": True, "ref": "https://x.invalid"}),
        (QA, {"node": "n1", "gate": "tests-red-first", "human": "yes"}),
        (QA, {"node": "n1"}),  # names no gate
        (CRITIC, {"node": "n2", "gate": "validator"}),  # :214, :237
        (ORCHESTRATOR, {"node": "n2", "gate": "critic-verdict"}),  # :261
    ],
)
def test_another_agents_gate_a_persons_verdict_or_no_gate_denies(
    bundle: Bundle, agent: str, arguments: Mapping[str, object]
) -> None:
    assert rule_of(as_agent(bundle, agent, "record_gate", arguments)) == "typed-arguments"


def test_the_gate_reason_names_the_gate_and_the_agent(bundle: Bundle) -> None:
    denied = as_agent(bundle, CRITIC, "record_gate", {"node": "n2", "gate": "validator"})
    assert isinstance(denied, Deny) and "validator" in denied.reason and "critic" in denied.reason


@pytest.mark.parametrize(
    ("agent", "tool", "arguments", "allowed"),
    [
        (ORCHESTRATOR, "evidence_attach", {"kind": "test-report", "path": "r.xml"}, True),
        (ORCHESTRATOR, "evidence_attach", {"kind": "scan-report", "path": "s.sarif"}, True),
        (ORCHESTRATOR, "evidence_attach", {"kind": "sbom", "path": "s.json"}, False),
        (ORCHESTRATOR, "evidence_attach", {"path": "s.json"}, False),
        ("sdlc-platform/mcp-engineer", "evidence_attach", {"kind": "scan-report", "path": "s.sarif"}, False),
        ("sdlc-backend/java-engineer", "evidence_attach", {"kind": "sbom", "path": "s.json"}, True),
        ("sdlc-core/security-reviewer", "delivery_verify", {"node": "d1", "build_only": True}, True),
        ("sdlc-core/security-reviewer", "delivery_verify", {"node": "d1", "build_only": False}, False),
        ("sdlc-core/security-reviewer", "delivery_verify", {"node": "d1", "build_only": 1}, False),
        ("sdlc-core/security-reviewer", "delivery_verify", {"node": "d1"}, False),
        ("sdlc-release/release-manager", "delivery_verify", {"node": "d1"}, True),
        (ORCHESTRATOR, "rules_register", {"subcommand": "confirm"}, True),
        (ORCHESTRATOR, "rules_register", {"subcommand": "candidates"}, False),
        ("sdlc-reverse/rules-extractor", "rules_register", {"subcommand": "validate"}, True),
        ("sdlc-reverse/rules-extractor", "rules_register", {"subcommand": "confirm"}, False),  # only the orchestrator
    ],
)
def test_typed_tools_take_only_the_arguments_their_agent_is_granted(
    bundle: Bundle, agent: str, tool: str, arguments: Mapping[str, object], allowed: bool
) -> None:
    decision = as_agent(bundle, agent, tool, arguments)
    if allowed:
        assert decision == Allow()
    else:
        assert rule_of(decision) == "typed-arguments"


# --- stop rules after the turn: require-verdict, verdict-written (SDD §9.1, §9.3; owner 2026-12-22), pushed (M1) -----
# The engine answers Finish, Resume(reason) up to its bound (default 2), then Block(reason); 5c's plugin acts on it.


def after(bundle: Bundle, state: FakeState, agent: str, resumes: int = 0, **run: str) -> Finish | Resume | Block:
    engine = PolicyEngine(bundle, sink=MemorySink(), stop_rules=rules.STOP_RULES, state=lambda r: state)
    return engine.after_turn(replace(JAVA, agent=agent, **run), resumes)


@pytest.mark.parametrize("status", ["running", "awaiting-gates", "failed"])
def test_the_orchestrator_cannot_finish_with_a_dispatched_node_open(bundle: Bundle, status: str) -> None:
    """m04f.test.ts:47; m04f-review.test.ts:77."""
    state = FakeState(node_statuses={"N01": "complete", "N02": status})
    held = after(bundle, state, ORCHESTRATOR)
    assert isinstance(held, Resume) and held.rule == "require-verdict"
    assert f"N02 ({status})" in held.reason and "N01" not in held.reason and "node_complete" in held.reason


@pytest.mark.parametrize(
    "statuses",
    [
        {},  # nothing dispatched
        {"N01": "complete", "N02": "blocked"},  # escalated
        {"N01": "awaiting-merge"},  # m20c-hooks.test.ts:657: three-level, awaiting its merge
        {"N01": "pending", "N02": "ready"},  # not dispatched
    ],
)
def test_the_orchestrator_finishes_when_every_dispatched_node_is_done_or_escalated(
    bundle: Bundle, statuses: Mapping[str, str]
) -> None:
    """m04f.test.ts:59."""
    assert after(bundle, FakeState(node_statuses=statuses), ORCHESTRATOR) == Finish()


@pytest.mark.parametrize(
    "state",
    [
        FakeState(node_statuses={"N01": "running"}, plan_state="paused-budget"),
        FakeState(node_statuses={"N01": "running"}, tallies=(Spend("plan", 100.0, 100.0),)),
    ],
)
def test_the_orchestrator_finishes_at_the_budget(bundle: Bundle, state: FakeState) -> None:
    """m04f-review.test.ts:47: at the budget nothing can complete (cost-guard)."""
    assert after(bundle, state, ORCHESTRATOR) == Finish()


def test_a_reviewer_cannot_finish_until_a_verdict_names_its_run(bundle: Bundle) -> None:
    """m04f.test.ts:104, :114; m05e.test.ts:167, :220: another run's verdict does not release this one.
    m09d-records.test.ts:69: the reason names the typed tool that records it."""
    for verdicts in (frozenset(), frozenset({"run-2"})):
        held = after(bundle, FakeState(verdicts=verdicts), CRITIC)
        assert isinstance(held, Resume) and held.rule == "verdict-written" and "record_verdict" in held.reason
    assert after(bundle, FakeState(verdicts=frozenset({"run-1"})), CRITIC) == Finish()


def test_a_reviewer_outside_a_change_and_an_author_are_never_held(bundle: Bundle) -> None:
    """m04f-review.test.ts:87; m04f.test.ts:66, :123 (each rule binds its role only)."""
    assert after(bundle, FakeState(), CRITIC, change_id="") == Finish()
    open_and_unrecorded = FakeState(node_statuses={"N01": "running"})
    assert after(bundle, open_and_unrecorded, "sdlc-backend/java-engineer") == Finish()


def test_a_run_in_a_change_cannot_finish_with_commits_origin_lacks(bundle: Bundle) -> None:
    """Critic M1 (owner 2026-12-29): a run that ends with commits it never pushed loses them with its workspace, so the
    finish is held, telling the agent to push; an author and a reviewer alike, as each commits only what it may."""
    for agent in ("sdlc-backend/java-engineer", CRITIC):
        held = after(bundle, FakeState(ahead=2, verdicts=frozenset({"run-1"})), agent)
        assert isinstance(held, Resume) and held.rule == "pushed"
        assert "2 commit(s)" in held.reason and "push" in held.reason
    assert after(bundle, FakeState(ahead=0), "sdlc-backend/java-engineer") == Finish()


def test_a_run_outside_a_change_is_never_held_for_its_commits(bundle: Bundle) -> None:
    """An eval run's scratch node commits and never pushes: it has no `push` (`evals._node_tools`), and no change."""
    assert after(bundle, FakeState(ahead=3), "sdlc-backend/java-engineer", change_id="") == Finish()


def test_after_the_bound_the_hold_blocks(bundle: Bundle) -> None:
    """SDD §9.1: resume up to the bound (default 2), then end the run blocked (m04f-review.test.ts:151)."""
    state = FakeState(node_statuses={"N01": "running"})
    assert isinstance(after(bundle, state, ORCHESTRATOR, resumes=1), Resume)
    blocked = after(bundle, state, ORCHESTRATOR, resumes=2)
    assert isinstance(blocked, Block) and blocked.rule == "require-verdict" and "N01 (running)" in blocked.reason
    engine = PolicyEngine(bundle, sink=MemorySink(), stop_rules=rules.STOP_RULES, state=lambda r: state, resume_bound=0)
    assert isinstance(engine.after_turn(replace(JAVA, agent=ORCHESTRATOR), 0), Block)


def test_a_stop_that_cannot_be_judged_blocks(bundle: Bundle) -> None:
    """Fail closed: an unreadable plan or verdict, no bundle, an unknown agent."""
    for state, agent in (
        (FakeState(node_statuses=None), ORCHESTRATOR),
        (FakeState(verdicts=None), CRITIC),
        (FakeState(ahead=None), "sdlc-backend/java-engineer"),
    ):
        blocked = after(bundle, state, agent)
        assert isinstance(blocked, Block) and blocked.rule == "fail-closed"
    assert isinstance(after(bundle, FakeState(), "sdlc-core/nobody"), Block)
    unloaded = PolicyEngine(None, sink=MemorySink(), stop_rules=rules.STOP_RULES)
    assert isinstance(unloaded.after_turn(JAVA, 0), Block)
