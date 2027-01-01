"""`sdlc run --node <id> --local` (SDD §6.4): the worker in-process, configured from the environment, on a repository
whose origin is a local bare repository. The command prints the run's outcome; exit 0 when it succeeded, 1 when it
did not or was refused, 2 for invalid usage. The test gateway key is never printed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sdlc_cli.cli import LocalSeams, run
from test_local import KEY, config
from test_run_local import Racing, bundle, git, one_branch, scripted  # noqa: F401

NODE = "N13-requirements"


def env(tmp_path: Path) -> dict[str, str]:
    c = config(tmp_path)
    return {
        "SDLC_GATEWAY_URL": c.gateway_url,
        "SDLC_TEST_GATEWAY_KEY": KEY,
        "SDLC_RUN_IMAGE": c.image,
        "SDLC_EGRESS_PROXY": c.proxy,
        "SDLC_RUN_VOLUME": str(c.volume),
        "SDLC_MEMORY_ROOT": str(c.memory_root),
    }


def sdlc(repo: Path, tmp_path: Path, *argv: str, environ: dict[str, str] | None = None) -> tuple[int, str]:
    lines: list[str] = []
    seams = LocalSeams(
        env=env(tmp_path) if environ is None else environ,
        docker=Racing(repo=repo, node_id=NODE),
        models=scripted,
    )
    code = run([*argv, "--cwd", str(repo)], out=lines.append, local=seams)
    text = "\n".join(lines)
    assert KEY not in text
    return code, text


def test_a_local_run_prints_its_outcome_and_exits_0(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local", "--json")
    assert code == 0, text
    data: dict[str, Any] = json.loads(text)
    assert (data["ok"], data["node"], data["run"], data["nodeStatus"]) == (True, NODE, "succeeded", "awaiting-gates")
    assert data["runId"].startswith("run-")
    code, text = sdlc(one_branch, tmp_path, "plan", "status")
    assert code == 0 and NODE in text


def test_its_text_names_the_run_and_the_node(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local")
    assert code == 0, text
    assert f"{NODE}: run succeeded; node awaiting-gates" in text and "run-" in text


def test_a_run_that_did_not_succeed_exits_1(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    lines: list[str] = []
    seams = LocalSeams(env=env(tmp_path), docker=Racing(repo=one_branch, node_id=NODE), models=broken)
    code = run(["run", "--node", NODE, "--local", "--cwd", str(one_branch)], out=lines.append, local=seams)
    assert code == 1, lines
    assert f"{NODE}: run failed; node pending" in "\n".join(lines)


def test_a_kept_workspace_is_named_in_the_text_and_the_json(
    one_branch: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Critic M1: a run that ended with commits origin lacks keeps its workspace; the person is told where."""
    import sdlc_worker.local as local
    from sdlc_runtime.outcome import Outcome
    from sdlc_runtime.tally import Taken
    from sdlc_worker.run import Ran

    kept = tmp_path / "volume" / "worktrees" / "run-1"
    ended = Ran("run-1", Outcome("failed", "pending", reason="the run raised OSError"), Taken([], 0.0), kept=kept)
    monkeypatch.setattr(local, "run_local", lambda *a, **k: ended)
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local")
    assert code == 1 and f"kept its workspace at {kept}: it has commits origin lacks" in text
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local", "--json")
    assert json.loads(text)["kept"] == str(kept)


def broken(name: str, max_tokens: int) -> Any:
    raise RuntimeError("the gateway is down")


def test_without_local_it_is_invalid_usage(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE)
    assert code == 2 and "--local" in text


def test_a_missing_variable_is_invalid_usage_naming_it(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    environ = {k: v for k, v in env(tmp_path).items() if k != "SDLC_RUN_IMAGE"}
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local", environ=environ)
    assert code == 2 and "SDLC_RUN_IMAGE" in text


def test_a_refusal_exits_1_and_writes_nothing(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    git(one_branch, "remote", "set-url", "origin", "https://github.com/test-org/app.git")
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local", "--json")
    assert code == 1 and "local bare repository" in json.loads(text)["error"]


def test_the_help_lists_run(one_branch: Path, tmp_path: Path) -> None:  # noqa: F811
    code, text = sdlc(one_branch, tmp_path, "--help")
    assert code == 0 and "{init,plan,gate,audit,run,evals}" in text


def test_a_local_run_installs_the_runtimes_tracer_provider_from_its_environment(
    one_branch: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """SDD §14: the runtime installs an SDK tracer provider at start-up, from the command's environment."""
    from sdlc_runtime import telemetry

    seen: list[dict[str, str]] = []
    monkeypatch.setattr(telemetry, "install", lambda environ: seen.append(dict(environ)))
    named = {**env(tmp_path), "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector.test:4318"}
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local", environ=named)
    assert code == 0, text
    assert seen == [named]


def test_a_key_left_unrevoked_is_named_and_the_run_is_not_reported_clean(
    one_branch: Path,  # noqa: F811
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Security review of 9982374: a run key the broker did not revoke lives until its expiry, so a succeeded run with
    one exits 1 and says so, by the error's type."""
    import sdlc_worker.local as local
    from sdlc_runtime.outcome import Outcome
    from sdlc_runtime.tally import Taken
    from sdlc_worker.run import Ran

    ended = Ran("run-1", Outcome("succeeded", "awaiting-gates"), Taken([], 0.0), unrevoked="BrokerError")
    monkeypatch.setattr(local, "run_local", lambda *a, **k: ended)
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local")
    assert code == 1 and "its gateway key was not revoked (BrokerError): it ends at its expiry" in text
    code, text = sdlc(one_branch, tmp_path, "run", "--node", NODE, "--local", "--json")
    assert code == 1 and json.loads(text)["unrevoked"] == "BrokerError"
