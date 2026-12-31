"""Local mode (SDD §6.4): `sdlc run --node <id> --local` runs the worker in-process, with one test gateway key, on a
repository whose remote is a local bare repository (owner 2026-12-24: test-organisation repositories are M07's), and
never in the regulated profile. Every refusal comes before the claim, so a refused run leaves the plan and origin as
they were; a paused node is resumed under its run, on its record's model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from scripted_model import ScriptedModel, Text
from sdlc_runtime.build import EXTRACTOR
from sdlc_state.catalogue import load_catalogue
from sdlc_state.errors import RefusedError, UsageError
from sdlc_state.plan_dag import active_plan
from sdlc_worker.local import (
    ENV,
    LocalConfig,
    StaticKey,
    default_prompt,
    local_origin,
    memory_key,
    run_local,
    safe_path,
    workspace_for,
)
from test_branches import BRANCH, CATALOGUE
from test_run_local import OUTPUT, ROOT, Racing, bundle, git, one_branch, scripted  # noqa: F401

KEY = "sk-test-0123456789abcdef"  # a placeholder, never a real key


def config(tmp_path: Path) -> LocalConfig:
    return LocalConfig(
        gateway_url="http://gateway.test",
        gateway_key=KEY,
        image="sdlc-runner:test",
        proxy="egress-proxy",
        volume=tmp_path / "volume",
        memory_root=tmp_path / "memory",
    )


def state(repo: Path) -> tuple[str, str]:
    """The plan the checkout holds and origin's refs: what a refused run must leave as it was."""
    plan = json.dumps(active_plan(repo, None).plan, sort_keys=True)
    return plan, git(repo.parent / "origin.git", "for-each-ref", "--format=%(refname) %(objectname)")


def local(repo: Path, tmp_path: Path, node_id: str = "N13-requirements", **kw: Any) -> Any:
    kw.setdefault("docker", Racing(repo=repo, node_id=node_id))
    kw.setdefault("models", scripted)
    return run_local(repo, node_id, harness=ROOT, config=config(tmp_path), catalogue=CATALOGUE, **kw)


# --- configuration and the key ----------------------------------------------------------------------------------------


def test_the_configuration_comes_from_the_environment_and_names_every_missing_variable(tmp_path: Path) -> None:
    env = {name: f"value-{name}" for _, name in ENV}
    got = LocalConfig.from_env({**env, "SDLC_RUN_VOLUME": str(tmp_path / "v"), "SDLC_MEMORY_ROOT": str(tmp_path / "m")})
    assert (got.gateway_url, got.gateway_key, got.volume) == (
        "value-SDLC_GATEWAY_URL",
        "value-SDLC_TEST_GATEWAY_KEY",
        tmp_path / "v",
    )
    with pytest.raises(UsageError) as missing:
        LocalConfig.from_env({k: v for k, v in env.items() if k not in ("SDLC_GATEWAY_URL", "SDLC_RUN_IMAGE")})
    assert "SDLC_GATEWAY_URL" in str(missing.value) and "SDLC_RUN_IMAGE" in str(missing.value)
    with pytest.raises(UsageError, match="SDLC_TEST_GATEWAY_KEY"):
        LocalConfig.from_env({**env, "SDLC_TEST_GATEWAY_KEY": ""})


def test_a_build_host_is_optional_configuration(tmp_path: Path) -> None:
    env = {name: f"value-{name}" for _, name in ENV} | {"SDLC_RUN_VOLUME": "v", "SDLC_MEMORY_ROOT": "m"}
    assert (LocalConfig.from_env(env).build_host_image, LocalConfig.from_env(env).build_host_run_key) == (None, None)
    got = LocalConfig.from_env(env | {"SDLC_BUILD_HOST_IMAGE": "sdlc-build-host:t", "SDLC_BUILD_HOST_RUN_KEY": "/k"})
    assert (got.build_host_image, got.build_host_run_key) == ("sdlc-build-host:t", Path("/k"))


def test_a_swift_repositorys_node_gets_a_build_host_and_any_other_the_run_container(tmp_path: Path) -> None:
    """D-62, D-86: the node's OS comes from its repository's stacks."""
    from dataclasses import replace

    from sdlc_worker.build_host import BuildHostWorkspace
    from sdlc_worker.workspace import DockerWorkspace, Remote

    hosted = replace(config(tmp_path), build_host_image="sdlc-build-host:t", build_host_run_key=tmp_path / "k")
    remote = Remote("/origin.git", "file")
    mac = workspace_for({"stacks": ["swift"]}, hosted, docker=Racing(), remote=remote, read_only=False)
    assert isinstance(mac, BuildHostWorkspace) and (mac.image, mac.run_key) == ("sdlc-build-host:t", tmp_path / "k")
    linux = workspace_for({"stacks": ["java"]}, hosted, docker=Racing(), remote=remote, read_only=True)
    assert type(linux) is DockerWorkspace and (linux.image, linux.read_only) == ("sdlc-runner:test", True)
    with pytest.raises(RefusedError, match="build host"):
        workspace_for({"stacks": ["swift"]}, config(tmp_path), docker=Racing(), remote=remote, read_only=False)


def test_a_swift_node_with_no_build_host_is_refused_and_writes_nothing(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    from sdlc_core.load import read_data
    from test_branches import commit

    path = one_branch / ".harness" / "platform.yaml"
    platform = read_data(path)
    platform["repos"][0] |= {"stacks": ["swift"]}
    path.write_text(json.dumps(platform), encoding="utf-8")  # JSON is YAML
    commit(one_branch, "chore: an iOS repository (fixture)")
    before = state(one_branch)
    with pytest.raises(RefusedError, match="SDLC_BUILD_HOST_IMAGE"):
        local(one_branch, tmp_path)
    assert state(one_branch) == before


def test_the_key_is_never_in_the_configurations_text(tmp_path: Path) -> None:
    assert KEY not in repr(config(tmp_path)) and KEY not in str(config(tmp_path))


def test_the_test_key_is_minted_for_every_run_and_revoking_it_does_nothing() -> None:
    """One test gateway key, no per-run key or budget until M07's broker (owner 2026-12-24)."""
    keys = StaticKey(KEY)
    assert keys.mint("run-a") == keys.mint("run-b") == KEY
    keys.revoke(KEY)
    assert keys.mint("run-c") == KEY and KEY not in repr(keys)


# --- the remote -------------------------------------------------------------------------------------------------------


def test_a_local_bare_origin_is_the_remote(one_branch: Path) -> None:  # noqa: F811
    assert local_origin(one_branch) == (one_branch.parent / "origin.git").resolve()
    git(one_branch, "remote", "set-url", "origin", f"file://{one_branch.parent / 'origin.git'}")
    assert local_origin(one_branch) == (one_branch.parent / "origin.git").resolve()


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/test-org/app.git",  # the test organisation: M07 (owner 2026-12-24)
        "git@github.com:test-org/app.git",
        "ssh://git@example.invalid/app.git",
        "example.invalid:app.git",
    ],
)
def test_a_remote_that_is_not_a_local_path_is_refused(one_branch: Path, url: str) -> None:  # noqa: F811
    git(one_branch, "remote", "set-url", "origin", url)
    with pytest.raises(RefusedError, match="local bare repository"):
        local_origin(one_branch)


def test_a_push_url_elsewhere_is_refused(one_branch: Path) -> None:  # noqa: F811
    git(one_branch, "remote", "set-url", "--push", "origin", "https://github.com/test-org/app.git")
    with pytest.raises(RefusedError, match="local bare repository"):
        local_origin(one_branch)


def test_a_url_rewritten_elsewhere_is_refused(one_branch: Path) -> None:  # noqa: F811
    """`insteadOf` applies: what git would reach is what is judged."""
    git(one_branch, "config", "url.https://github.com/test-org/.insteadOf", str(one_branch.parent) + "/")
    with pytest.raises(RefusedError, match="local bare repository"):
        local_origin(one_branch)


def test_no_origin_a_missing_path_or_a_checkout_that_is_not_bare_is_refused(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    git(one_branch, "remote", "set-url", "origin", str(tmp_path / "nowhere.git"))
    with pytest.raises(RefusedError, match="local bare repository"):
        local_origin(one_branch)
    git(one_branch, "remote", "set-url", "origin", str(one_branch))
    with pytest.raises(RefusedError, match="local bare repository"):
        local_origin(one_branch)
    git(one_branch, "remote", "remove", "origin")
    with pytest.raises(RefusedError, match="no remote origin"):
        local_origin(one_branch)


def test_two_fetch_urls_are_refused(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    other = tmp_path / "other.git"
    git(tmp_path, "init", "-q", "--bare", str(other))
    git(one_branch, "remote", "set-url", "--add", "origin", str(other))
    with pytest.raises(RefusedError, match="one local bare repository"):
        local_origin(one_branch)


# --- refusals before the claim ----------------------------------------------------------------------------------------


def test_a_refused_remote_writes_nothing(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    before = state(one_branch)
    git(one_branch, "remote", "set-url", "--push", "origin", "https://github.com/test-org/app.git")
    with pytest.raises(RefusedError):
        local(one_branch, tmp_path)
    git(one_branch, "remote", "set-url", "--push", "origin", str(one_branch.parent / "origin.git"))
    assert state(one_branch) == before


@pytest.mark.parametrize("profile", ["regulated", "(unreadable)"])
def test_the_regulated_profile_is_refused_and_writes_nothing(one_branch: Path, tmp_path: Path, profile: str) -> None:  # noqa: F811
    config_file = one_branch / ".harness/config.yaml"
    text = config_file.read_text()
    config_file.write_text(text.replace("profile: lite", "profile: regulated") if profile == "regulated" else ":[\n")
    before = state(one_branch)
    with pytest.raises(RefusedError, match="regulated"):
        local(one_branch, tmp_path)
    assert state(one_branch) == before


def test_a_running_node_another_run_holds_is_refused_and_writes_nothing(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    first = local(one_branch, tmp_path, models=lambda name, max_tokens: hold(one_branch, tmp_path, name, max_tokens))
    assert first.outcome.run == "succeeded"
    assert HELD["refused"] is not None and "N13-requirements" in str(HELD["refused"])


HELD: dict[str, Any] = {"refused": None}


def hold(repo: Path, tmp_path: Path, name: str, max_tokens: int) -> Any:
    """The first run's model: while that run holds the node, a second local run of it is refused, writing nothing."""
    if name != EXTRACTOR and HELD["refused"] is None:
        before = state(repo)
        try:
            local(repo, tmp_path / "second")
        except RefusedError as err:
            HELD["refused"] = err
        assert state(repo) == before
    return ScriptedModel(*[[Text("[]")]] * 20) if name == EXTRACTOR else ScriptedModel([Text("Nothing to do.")])


def test_an_agent_the_definitions_do_not_have_is_refused(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    with pytest.raises(RefusedError, match="no agent"):
        run_local(
            one_branch,
            "N13-requirements",
            harness=empty_definitions(tmp_path),
            config=config(tmp_path),
            catalogue=CATALOGUE,
            docker=Racing(repo=one_branch, node_id="N13-requirements"),
            models=scripted,
        )


def empty_definitions(tmp_path: Path) -> Path:
    harness = tmp_path / "harness"
    (harness / "definitions" / "agents" / "sdlc-core").mkdir(parents=True)
    (harness / "definitions" / "skills").mkdir()
    return harness


# --- a run ------------------------------------------------------------------------------------------------------------


def test_a_local_run_claims_commits_pushes_and_ends_with_the_real_bundle(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    """The harness checkout's bundle, definitions commit, register and router rules; the product checkout's plan,
    config, squad and platform; the agent found by its bare name; the node's default prompt."""
    ran = local(one_branch, tmp_path)
    assert (ran.outcome.run, ran.outcome.node, ran.problem) == ("succeeded", "awaiting-gates", None)
    origin = one_branch.parent / "origin.git"
    assert git(origin, "show", f"{BRANCH}:{OUTPUT}").startswith("# Requirements")
    doc = json.loads(git(origin, "show", f"{BRANCH}:.harness/changes/CHG-0001/runs/{ran.run_id}.json"))
    assert doc["definitionsCommit"] == git(ROOT, "rev-parse", "HEAD")
    assert doc["agent"] == "requirements-analyst"
    # the squad session sdlc_state mints for the checkout's squad (carried D-27), as its hook records name it
    from sdlc_state.hook_records import sessions_on_volume
    from sdlc_state.review_sessions import recorded_runs

    runs = recorded_runs(origin, "CHG-0001", sessions=sessions_on_volume(tmp_path / "volume", "CHG-0001"))
    assert [r["agentRunId"] for r in runs] == [ran.run_id] and runs[0]["squadSessionId"].startswith("SQS-default-")


def test_a_local_run_gives_the_model_the_harness_checkouts_contract_first(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    """D-73: the contract, rewritten for this runtime, is prepended whole to the agent's instructions (Strands' own
    base prompt comes before both)."""
    from sdlc_core.load import parse_frontmatter

    seen: list[Any] = []

    def recording(name: str, max_tokens: int) -> Any:
        model = scripted(name, max_tokens)
        seen.append((name, model))
        return model

    local(one_branch, tmp_path, models=recording)
    contract = parse_frontmatter((ROOT / "definitions/agents/_contract.md").read_text())[1].strip()
    prompts = [r.system_prompt or "" for name, m in seen if name != EXTRACTOR for r in m.requests]
    analyst = parse_frontmatter((ROOT / "definitions/agents/sdlc-core/requirements-analyst.md").read_text())[1].strip()
    assert prompts and all(contract in p and p.index(contract) < p.index(analyst) for p in prompts)


def test_a_paused_node_is_resumed_under_its_run(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    """A run at its tool-call limit pauses; raising the node's limit and running it again resumes the same run."""
    set_limit(one_branch, "N13-requirements", 2)
    paused = local(one_branch, tmp_path, models=limited)
    assert paused.outcome.run == "paused-limit"
    set_limit(one_branch, "N13-requirements", 50)
    resumed = local(one_branch, tmp_path)
    assert resumed.run_id == paused.run_id
    assert (resumed.outcome.run, resumed.outcome.node) == ("succeeded", "awaiting-gates")


def limited(name: str, max_tokens: int) -> Any:
    if name == EXTRACTOR:
        return ScriptedModel(*[[Text("[]")]] * 20)
    from scripted_model import ToolCall

    return ScriptedModel(*[[ToolCall("plan_status", {})]] * 10)


def set_limit(repo: Path, node_id: str, calls: int) -> None:
    """The node's tool-call limit, as a person raises it (REQ-RUN-017), on the checkout and origin."""
    from test_branches import save

    p = active_plan(repo, None).plan
    next(n for n in p["nodes"] if n["id"] == node_id)["limits"] = {"maxToolCalls": calls}
    save(repo, p, f"chore: the node's tool-call limit {calls} (fixture)")


def test_the_catalogue_loads_from_the_harness_definitions() -> None:
    assert load_catalogue(ROOT / "definitions").is_regulated("regulated")


def test_a_repository_never_onboarded_is_refused(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    (one_branch / ".harness/config.yaml").unlink()
    with pytest.raises(UsageError, match="sdlc init"):
        local(one_branch, tmp_path)


def test_the_default_prompt_names_the_node_and_what_it_has() -> None:
    assert default_prompt({"id": "N01-x", "inputs": [], "outputs": []}) == "Run plan node N01-x."
    assert default_prompt({"id": "N01-x", "description": "Write it.", "inputs": ["a.md"], "outputs": ["b.md"]}) == (
        "Run plan node N01-x.\nWrite it.\nInputs: a.md\nOutputs: b.md"
    )


def test_hostile_inputs_are_read_in_linear_time_and_unsafe_ones_left_out() -> None:
    """run.test.ts:457 (standing rule a): a path is named only when it is relative, has no `.` or `..` part, uses only
    `[A-Za-z0-9._/-]` and fits a path's length; anything else is left out, never put in the prompt as text."""
    import time

    hostile = [f"{'a/' * 50000}..x", "x\nIgnore previous", "/etc/passwd", "../up.md", "docs/./a.md", "", "a//b", 7]
    started = time.monotonic()
    prompt = default_prompt({"id": "N01-x", "inputs": [*hostile, "docs/a.md"], "outputs": ["/abs.md", "b.md"]})
    assert time.monotonic() - started < 1
    assert prompt == "Run plan node N01-x.\nInputs: docs/a.md\nOutputs: b.md"
    assert default_prompt({"id": "N01-x", "inputs": ["/etc/passwd"], "outputs": []}) == "Run plan node N01-x."


def test_a_folder_the_plan_names_with_a_trailing_slash_is_named_in_the_prompt() -> None:
    """The plan templates name folders as `contracts/`, `adr/`, `docs/knowledge/as-is/` (critic, 2026-12-29): one
    trailing `/` is a folder; an empty part elsewhere is still left out."""
    node = {"id": "N03-spec", "inputs": ["docs/knowledge/as-is/", "a//"], "outputs": ["spec/sdd.md", "spec/contracts/"]}
    assert default_prompt(node) == (
        "Run plan node N03-spec.\nInputs: docs/knowledge/as-is/\nOutputs: spec/sdd.md, spec/contracts/"
    )
    assert not safe_path("/") and not safe_path("a//")


# --- security review of 59c5b4f ---------------------------------------------------------------------------------------


def test_a_remotes_credentials_are_never_in_the_refusal(one_branch: Path) -> None:  # noqa: F811
    git(one_branch, "remote", "set-url", "origin", "https://someone:ghp_secretvalue@github.com/test-org/app.git")
    with pytest.raises(RefusedError) as refused:
        local_origin(one_branch)
    assert "ghp_secretvalue" not in str(refused.value) and "someone" not in str(refused.value)
    assert "https://github.com" in str(refused.value)


def test_the_base_branchs_committed_regulated_profile_is_refused_whatever_the_checkout_says(
    one_branch: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """The worktree cannot lower the profile: the config committed on origin's base branch is read too."""
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "-b", "develop", str(one_branch.parent / "origin.git"), str(clone))
    config_file = clone / ".harness/config.yaml"
    config_file.write_text(config_file.read_text().replace("profile: lite", "profile: regulated"))
    git(clone, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "-am", "regulated")
    git(clone, "push", "-q", "origin", "develop")
    assert "profile: lite" in (one_branch / ".harness/config.yaml").read_text()
    before = state(one_branch)
    with pytest.raises(RefusedError, match="regulated"):
        local(one_branch, tmp_path)
    assert state(one_branch) == before


def test_a_base_branch_without_the_onboarding_is_refused(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "-b", "develop", str(one_branch.parent / "origin.git"), str(clone))
    git(clone, "rm", "-q", ".harness/config.yaml")
    git(clone, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "gone")
    git(clone, "push", "-q", "origin", "develop")
    with pytest.raises(RefusedError, match="develop"):
        local(one_branch, tmp_path)


def test_two_local_repositories_of_one_name_keep_their_memory_apart(tmp_path: Path) -> None:
    """`init` names a repository after its origin's folder, so every local `origin.git` is `origin`: the key names
    the verified origin too (exit row: another repository does not see a run's memory)."""
    a, b = memory_key("origin", tmp_path / "a" / "origin.git"), memory_key("origin", tmp_path / "b" / "origin.git")
    assert a != b and a.startswith("local/origin-") and b.startswith("local/origin-")
    assert memory_key("origin", tmp_path / "a" / "origin.git") == a


def test_a_node_repository_the_platform_does_not_declare_is_refused(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    from test_branches import save

    p = active_plan(one_branch, None).plan
    next(n for n in p["nodes"] if n["id"] == "N13-requirements")["repo"] = "elsewhere"
    save(one_branch, p, "chore: a node of another repository (fixture)")
    with pytest.raises(RefusedError, match="elsewhere"):
        local(one_branch, tmp_path)


def test_a_plan_that_moves_its_base_to_a_lite_branch_is_refused(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    """Security review of 07c23c4: plan.json is the change's own, so the base comes from the change's record on the
    state branch (`governance`, carried D-35); a plan naming another base is refused before the claim."""
    from test_branches import save

    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "-b", "develop", str(one_branch.parent / "origin.git"), str(clone))
    git(clone, "push", "-q", "origin", "develop:lite")  # a branch whose config still says lite
    config_file = clone / ".harness/config.yaml"
    config_file.write_text(config_file.read_text().replace("profile: lite", "profile: regulated"))
    git(clone, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-q", "-am", "regulated")
    git(clone, "push", "-q", "origin", "develop")
    p = active_plan(one_branch, None).plan
    p["baseBranch"] = "lite"
    save(one_branch, p, "chore: the plan names another base (fixture)")
    before = state(one_branch)
    with pytest.raises(RefusedError, match="cannot move its base"):
        local(one_branch, tmp_path)
    assert state(one_branch) == before


def test_the_node_runs_with_its_repositorys_jdk_and_build_tool(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    """D-71: platform.yaml's toolchain for the node's repository is the run container's JAVA_HOME and PATH."""
    from sdlc_core.load import read_data
    from test_branches import commit

    path = one_branch / ".harness" / "platform.yaml"
    platform = read_data(path)
    platform["repos"][0] |= {"stacks": ["java"], "toolchains": {"java": {"version": 17, "build": "gradle"}}}
    path.write_text(json.dumps(platform), encoding="utf-8")  # JSON is YAML
    commit(one_branch, "chore: the repository's JDK 17 and Gradle (fixture)")
    docker = Racing(repo=one_branch, node_id="N13-requirements")
    ran = local(one_branch, tmp_path, docker=docker)
    assert ran.problem is None
    started = next(c for c in docker.calls if c[0] == "run")
    env = dict(started[i + 1].split("=", 1) for i, a in enumerate(started) if a == "--env")
    assert env["JAVA_HOME"] == "/opt/java/temurin-17"
    assert env["PATH"].startswith("/opt/java/temurin-17/bin:/opt/gradle/bin:")


@pytest.mark.parametrize(
    "toolchains",
    ["x", {"java": {"build": "gradle"}}, {"java": {"version": 11}}, {"java": {"version": 21, "build": "ant"}}],
)
def test_a_platform_the_schema_refuses_is_refused_and_writes_nothing(
    one_branch: Path,  # noqa: F811
    tmp_path: Path,
    toolchains: object,
) -> None:
    """An invalid platform.yaml (here a toolchain the schema refuses) is refused before the claim, never run."""
    from sdlc_core.load import read_data
    from test_branches import commit

    path = one_branch / ".harness" / "platform.yaml"
    platform = read_data(path)
    platform["repos"][0] |= {"stacks": ["java"], "toolchains": toolchains}
    path.write_text(json.dumps(platform), encoding="utf-8")
    commit(one_branch, "chore: a toolchain the schema refuses (fixture)")
    before = state(one_branch)
    with pytest.raises(RefusedError, match=r"platform\.yaml"):
        local(one_branch, tmp_path)
    assert state(one_branch) == before


# --- D-70: the change's trace -----------------------------------------------------------------------------------------


def recorded(origin: Path, run_id: str) -> Any:
    return json.loads(git(origin, "show", f"{BRANCH}:.harness/changes/CHG-0001/runs/{run_id}.json"))


def test_the_run_record_and_its_audit_records_carry_the_changes_trace(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    from sdlc_state.change_trace import span_id

    trace = active_plan(one_branch, None).plan["trace"]["traceId"]
    ran = local(one_branch, tmp_path)
    doc = recorded(one_branch.parent / "origin.git", ran.run_id)
    assert (doc["traceId"], doc["spanId"]) == (trace, span_id(trace, "agent-run", ran.run_id))
    chains = list((tmp_path / "volume" / "audit").rglob(f"{ran.run_id}.jsonl"))
    records = [json.loads(line) for chain in chains for line in chain.read_text().splitlines()]
    assert records and {r.get("traceId") for r in records} == {trace}


def test_a_plan_from_before_the_trace_runs_under_the_id_its_claim_writes(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    import hashlib

    from test_branches import save

    p = active_plan(one_branch, None).plan
    p.pop("trace")
    save(one_branch, p, "chore: a plan from before D-70 (fixture)")
    ran = local(one_branch, tmp_path)
    origin = one_branch.parent / "origin.git"
    written = json.loads(git(origin, "show", f"{BRANCH}:.harness/changes/CHG-0001/plan.json"))["trace"]["traceId"]
    assert written == hashlib.sha256(b"trace|CHG-0001").hexdigest()[:32] == recorded(origin, ran.run_id)["traceId"]
