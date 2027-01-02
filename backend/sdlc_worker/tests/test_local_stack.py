"""The local stack's files, read without Docker (validator F-5, F-6): the egress proxy's config and allowlist (SDD
§6.5, §9.6), so CI checks what `test_container_docker.py` proves only where Docker runs. Ports the static half of
sdlc-harness `21adf8c` `docker/test/compose.test.mjs` (`file:line`)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from ruamel.yaml import YAML
from sdlc_runtime.gateway import TAG_HEADERS

REPO = Path(__file__).resolve().parents[3]
EGRESS = REPO / "docker" / "egress"


def hosts() -> list[str]:
    lines = (EGRESS / "allowlist.txt").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def access() -> list[str]:
    """squid.conf's `http_access` lines, in order: Squid takes the first that matches."""
    conf = (EGRESS / "squid.conf").read_text(encoding="utf-8")
    return [line for line in conf.splitlines() if line.startswith("http_access ")]


def test_the_proxy_matches_names_without_reverse_dns_and_tunnels_only_to_443() -> None:
    """compose.test.mjs:279. -n: no reverse lookups, so an IP literal never matches a name on the list (a crafted PTR
    record cannot tunnel out)."""
    conf = (EGRESS / "squid.conf").read_text(encoding="utf-8")
    assert re.search(r'^acl allowlist dstdomain -n "/etc/squid/allowlist\.txt"$', conf, re.M)
    assert re.findall(r"^acl SSL_ports port (.+)$", conf, re.M) == ["443"]
    assert re.findall(r"^acl Safe_ports port (.+)$", conf, re.M) == ["80", "443"]
    rules = access()
    assert rules[:2] == ["http_access deny !Safe_ports", "http_access deny CONNECT !SSL_ports"]  # before any allow
    assert rules[-1] == "http_access deny all"


def test_the_shell_port_allows_only_the_allowlist_and_the_web_port_only_its_credential_on_public_hosts() -> None:
    """compose.test.mjs:279, our two named ports: the shell's allow is the allowlist's, and nothing else of the shell's
    is allowed; the web port's denials come before its allow (owner 2026-12-23)."""
    rules = access()
    shell = [r for r in rules if "shell_port" in r]
    assert shell == ["http_access allow shell_port allowlist", "http_access deny shell_port"]
    web = [r for r in rules if "web_port" in r]
    assert web[-1] == "http_access allow web_port"
    assert set(web[:-1]) == {
        "http_access deny web_port !web_user",
        "http_access deny web_port !web_methods",
        "http_access deny web_port private_dst",
    }
    allows = [r for r in rules if r.startswith("http_access allow")]
    assert allows == ["http_access allow shell_port allowlist", "http_access allow web_port"]


def test_the_allowlist_names_the_registries_and_github_each_host_by_name_and_no_model_provider() -> None:
    """compose.test.mjs:279: models go through the gateway, never the sandbox (SDD §6.1, §12); no wildcard entry,
    since some subdomains serve anyone's content."""
    listed = hosts()
    for host in (
        "registry.npmjs.org",
        "pypi.org",
        "files.pythonhosted.org",
        "repo.maven.apache.org",
        "services.gradle.org",
        "api.nuget.org",
        "github.com",
        "api.github.com",
        "raw.githubusercontent.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "grype.anchore.io",
    ):
        assert host in listed, f"the allowlist lacks {host}"
    assert len(listed) == len(set(listed))
    for host in listed:
        assert not re.search(r"anthropic\.com|bedrock|amazonaws\.com|openai\.com", host), (
            f"{host}: models go through the gateway"
        )
        assert re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", host), (
            f"{host}: each host by name (no wildcard, port or path)"
        )


# --- the compose services (validator F-6, owner 2026-12-29: the egress proxy and the gateway in M06) ------------------

COMPOSE = REPO / "docker" / "compose.yaml"
UP = REPO / "docker" / "up.sh"
GATEWAY = ("gateway", "agentcore-signer", "gateway-db")


def services() -> dict[str, Any]:
    return dict(YAML(typ="safe").load(COMPOSE.read_text(encoding="utf-8"))["services"])


def test_every_image_is_pinned_by_digest_and_the_proxy_is_the_one_the_docker_tests_prove() -> None:
    """compose.test.mjs (pins): a tag alone can move. The proxy is `test_container_docker.py`'s, so what CI's Docker
    job proves is what the stack runs."""
    from test_container_docker import SQUID_IMAGE

    for name, service in services().items():
        assert re.fullmatch(r"[^@\s]+:[^@\s]+@sha256:[0-9a-f]{64}", service["image"]), name
    assert services()["egress-proxy"]["image"] == SQUID_IMAGE


def test_no_service_mounts_the_docker_socket_or_a_home_folder_or_is_privileged() -> None:
    """compose.test.mjs:90: the stack's services never hold the host."""
    for name, service in services().items():
        assert not service.get("privileged") and "pid" not in service and service.get("network_mode") != "host", name
        for volume in service.get("volumes", []):
            source = str(volume).split(":")[0]
            assert "docker.sock" not in source and not source.startswith(("~", "/Users", "/home", "${HOME")), name


def test_the_gateway_prices_from_its_bundled_map_and_fetches_none_at_start() -> None:
    """Critic 2026-12-29: LiteLLM otherwise downloads its price map from GitHub at start (the tally, D-33, reads the
    bundled one too)."""
    assert services()["gateway"]["environment"]["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"


def test_the_proxy_reads_its_config_read_only_and_the_web_routes_hash_only_as_a_secret() -> None:
    proxy = services()["egress-proxy"]
    assert sorted(proxy["volumes"]) == [
        "./egress/allowlist.txt:/etc/squid/allowlist.txt:ro",
        "./egress/squid.conf:/etc/squid/squid.conf:ro",
    ]
    assert proxy["secrets"] == [{"source": "web_route_passwd", "target": "/etc/squid/web-route.passwd"}]
    assert proxy["networks"] == ["proxy-out"]  # its own way out; the worker connects it to each run's network


def test_the_proxys_container_name_is_the_one_local_mode_connects() -> None:
    """The worker connects the proxy to a run's network by name (`RunSpec.proxy`, SDLC_EGRESS_PROXY)."""
    example = (REPO / ".env.example").read_text(encoding="utf-8")
    assert f"SDLC_EGRESS_PROXY={services()['egress-proxy']['container_name']}\n" in example


def test_only_the_signer_holds_aws_credentials() -> None:
    """compose.test.mjs (only the gateway holds AWS credentials), ours: LiteLLM's routes go through the signer (D-27),
    so the signer is the one service with them, from its secret, never the environment Compose passes."""
    for name, service in services().items():
        env, secrets = service.get("environment") or {}, service.get("secrets") or []
        aws = [key for key in env if key.startswith("AWS_")] + [s for s in secrets if "aws" in str(s)]
        if name == "agentcore-signer":
            assert env["AWS_SHARED_CREDENTIALS_FILE"] == "/run/secrets/gateway_aws_credentials"
            assert secrets == ["gateway_aws_credentials"]
            assert not {"AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} & set(env)
        else:
            assert aws == [], name


def test_no_secret_is_in_the_environment_compose_passes_and_every_secret_is_a_file_in_the_secrets_folder() -> None:
    """REQ-SEC-007: the gateway admin key and the database password are Docker secrets, read in the container."""
    for name, service in services().items():
        for key, value in (service.get("environment") or {}).items():
            assert not re.search(r"KEY|PASSWORD|SECRET|TOKEN|DATABASE_URL", key) or key.endswith("_FILE"), (name, key)
            # interpolated only for what is no secret: the router's URL and the broker's per-run ceiling
            assert "${" not in str(value) or key in ("AGENTCORE_GATEWAY_URL", "SDLC_BROKER_RUN_CEILING_USD"), (
                name,
                key,
            )
    files = YAML(typ="safe").load(COMPOSE.read_text(encoding="utf-8"))["secrets"]
    for name, secret in files.items():
        assert re.fullmatch(r"\$\{SDLC_SECRETS_DIR:\?[^}]*\}/[a-z.-]+", secret["file"]), name
    db = services()["gateway-db"]["environment"]
    assert db["POSTGRES_PASSWORD_FILE"] == "/run/secrets/gateway_db_password"  # noqa: S105 - a path, not a password


def test_the_gateway_fails_closed_on_a_secret_it_cannot_read_or_that_is_empty() -> None:
    script = services()["gateway"]["entrypoint"][-1]
    assert 'k="$$(cat /run/secrets/gateway_master_key)" && p="$$(cat /run/secrets/gateway_db_password)" &&' in script
    assert '[ -n "$$k" ] && [ -n "$$p" ] &&' in script
    assert '[ "$${#k}" -ge 32 ] &&' in script  # security review 2026-12-29: a key up.sh wrote short is refused too
    assert script.rstrip().endswith("exec litellm --config /app/config/litellm.yaml --port 4000")


def test_the_gateway_and_the_signer_drop_every_capability_and_new_privileges() -> None:
    """compose.test.mjs (cap_drop): the services that call out with the stack's credentials."""
    for name in ("gateway", "agentcore-signer"):
        service = services()[name]
        assert service["cap_drop"] == ["ALL"] and "no-new-privileges:true" in service["security_opt"], name


def test_only_the_gateway_publishes_a_port_and_only_on_loopback() -> None:
    for name, service in services().items():
        assert service.get("ports", []) == (["127.0.0.1:4000:4000"] if name == "gateway" else []), name


def test_the_database_and_the_router_are_internal_and_each_reached_by_the_gateway_only() -> None:
    """The gateway's database and the signer each sit on an internal network only the gateway shares."""
    networks = YAML(typ="safe").load(COMPOSE.read_text(encoding="utf-8"))["networks"]
    assert networks["db"] == {"internal": True} and networks["router"] == {"internal": True}
    on = {name: set(service["networks"]) for name, service in services().items()}
    assert {n for n, nets in on.items() if "db" in nets} == {"gateway", "gateway-db"}
    assert {n for n, nets in on.items() if "router" in nets} == {"gateway", "agentcore-signer"}
    assert on["gateway-db"] == {"db"}


def test_each_service_that_calls_out_has_its_own_way_out() -> None:
    """Security review 2026-12-29: the signer answers anything that reaches it with signed AgentCore calls, so it
    shares a network with the gateway only; the proxy, which every run reaches, shares none with the gateway's side."""
    on = {name: set(service["networks"]) for name, service in services().items()}
    assert on["agentcore-signer"] == {"router", "signer-out"}
    assert on["egress-proxy"] == {"proxy-out"}
    for network in ("signer-out", "proxy-out"):
        assert len([n for n, nets in on.items() if network in nets]) == 1, network
    shared = {n for n, nets in on.items() if n != "agentcore-signer" and nets & on["agentcore-signer"]}
    assert shared == {"gateway"}


def rendered() -> dict[str, Any]:
    """The gateway's config as `up.sh` renders it (`sdlc_worker.gateway_config`) from the register and the rules."""
    import json

    from sdlc_core.load import read_data
    from sdlc_core.schemas.model_register import Model
    from sdlc_worker.gateway_config import render

    register = Model.model_validate(read_data(REPO / "governance/models.yaml"))
    rules = json.loads((REPO / "governance/router-rules.json").read_text(encoding="utf-8"))
    return dict(render(register, rules).litellm)


def test_the_gateway_sends_no_prompt_or_completion_to_the_collector() -> None:
    """SDD §14: records hold hashes and pointers, never content. LiteLLM's otel callback puts messages on its spans
    unless message logging is off, which forces its NO_CONTENT mode (security review 2026-12-29). Read from the
    rendered config, which the gateway now runs (D-94), no longer the spike's."""
    config = rendered()
    assert "otel" in config["litellm_settings"]["callbacks"]
    assert config["litellm_settings"]["turn_off_message_logging"] is True


def test_every_tag_the_model_sends_is_a_spend_tag_in_the_gateways_logs() -> None:
    """LiteLLM logs only the headers `extra_spend_tag_headers` lists (REQ-MDL-003)."""
    assert rendered()["litellm_settings"]["extra_spend_tag_headers"] == list(TAG_HEADERS)


def test_the_gateway_reads_the_rendered_config_folder_read_only_and_no_render_is_committed() -> None:
    """D-94: the config `up.sh` renders from the register, mounted as a folder (a render replaces its files, and a file
    mount would keep the old one); the rendered folder is ignored by git."""
    assert services()["gateway"]["volumes"] == ["./gateway/rendered:/app/config:ro"]
    assert (
        services()["gateway"]["entrypoint"][-1]
        .rstrip()
        .endswith("exec litellm --config /app/config/litellm.yaml --port 4000")
    )
    assert "/docker/gateway/rendered/" in (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_the_signers_healthcheck_reads_its_cached_probe_and_the_gateway_waits_for_it() -> None:
    """Owner 2027-01-01: Docker's healthcheck reads the signer's cached probe, and the gateway waits on
    `service_healthy`, with a start window that covers the first probe."""
    check = services()["agentcore-signer"]["healthcheck"]
    assert "http://127.0.0.1:8080/health" in " ".join(check["test"]) and check["start_period"]
    assert services()["gateway"]["depends_on"]["agentcore-signer"] == {"condition": "service_healthy"}


def test_the_key_broker_runs_alone_on_a_network_with_the_gateway_with_only_its_own_secrets() -> None:
    """ADR-0015 decision 7: its own container with only its own secrets and, read-only, the rendered config, on a
    network only the worker (M07's later batch) and the gateway join; no published port."""
    broker = services()["key-broker"]
    assert broker["image"] == services()["gateway"]["image"]  # the pinned LiteLLM image: python3, standard library
    assert broker["entrypoint"] == ["python3", "-u", "/app/broker.py"]
    assert sorted(broker["volumes"]) == [
        "../backend/sdlc_worker/src/sdlc_worker/broker.py:/app/broker.py:ro",
        "./gateway/rendered:/app/config:ro",
    ]
    assert broker["secrets"] == ["broker_key", "broker_credential_hash"]
    assert broker["environment"] == {
        "SDLC_BROKER_GATEWAY_URL": "http://gateway:4000",
        "SDLC_BROKER_KEY_FILE": "/run/secrets/broker_key",
        "SDLC_BROKER_CREDENTIAL_HASH_FILE": "/run/secrets/broker_credential_hash",
        "SDLC_BROKER_TEAMS": "/app/config/teams.json",
        "SDLC_BROKER_RUN_CEILING_USD": "${SDLC_BROKER_RUN_CEILING_USD:?set the per-run ceiling (see .env.example)}",
    }
    assert broker["cap_drop"] == ["ALL"] and "no-new-privileges:true" in broker["security_opt"]
    assert broker["networks"] == ["keys"] and "ports" not in broker
    assert broker["depends_on"]["gateway"] == {"condition": "service_healthy"}
    assert "http://127.0.0.1:8090/health" in " ".join(broker["healthcheck"]["test"])
    networks = YAML(typ="safe").load(COMPOSE.read_text(encoding="utf-8"))["networks"]
    assert networks["keys"] == {"internal": True}
    on = {name: set(service["networks"]) for name, service in services().items()}
    assert {n for n, nets in on.items() if "keys" in nets} == {"gateway", "key-broker"}


def test_the_signer_is_docker_gateway_signer_py_read_only() -> None:
    """Owner 2027-01-01: the signer moved from the spike to `docker/gateway/signer.py`, a standalone script run in the
    pinned LiteLLM image (it has boto3), mounted read-only."""
    assert services()["agentcore-signer"]["volumes"] == ["./gateway/signer.py:/app/signer.py:ro"]
    assert (REPO / "docker/gateway/signer.py").is_file() and not (REPO / "spikes/gateway/agentcore_signer.py").exists()


def test_up_writes_no_secret_when_one_cannot_be_generated(tmp_path: Path) -> None:
    """Security review 2026-12-29: a generator that fails must not leave a predictable secret (`sk-` alone)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("openssl", "docker"):
        (bin_dir / tool).write_text("#!/bin/sh\nexit 1\n")
        (bin_dir / tool).chmod(0o755)
    folder = tmp_path / "secrets"
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "SDLC_SECRETS_DIR": str(folder),
        "SDLC_AGENTCORE_GATEWAY_URL": "https://example.invalid",
    }
    done = subprocess.run(["bash", str(UP)], capture_output=True, text=True, env=env, check=False, timeout=30)  # noqa: S607
    assert done.returncode != 0
    assert sorted(p.name for p in folder.iterdir()) == []


@pytest.mark.parametrize("folder", ["relative/secrets", str(REPO / "secrets")])
def test_up_refuses_a_secrets_folder_that_is_relative_or_inside_the_repository(folder: str, tmp_path: Path) -> None:
    """REQ-SEC-007: never in a repository. It refuses before it writes anything or calls Docker."""
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "SDLC_SECRETS_DIR": folder}
    done = subprocess.run(["bash", str(UP)], capture_output=True, text=True, env=env, check=False, timeout=30)  # noqa: S607
    assert done.returncode == 2, done.stderr
    assert not (REPO / "secrets").exists()


def test_up_reads_the_secrets_folder_by_its_real_path_and_refuses_one_in_the_run_volume(tmp_path: Path) -> None:
    """Critic and validator 2026-12-29: `..` cannot walk back into the repository, and the run volume (which run
    containers mount) never holds a secret (REQ-SEC-007)."""
    volume = tmp_path / "volume"
    volume.mkdir()
    for folder in (str(REPO / "docker" / ".." / "secrets"), str(volume / "secrets"), str(volume)):
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "SDLC_SECRETS_DIR": folder}
        env["SDLC_RUN_VOLUME"] = str(volume)
        done = subprocess.run(["bash", str(UP)], capture_output=True, text=True, env=env, check=False, timeout=30)  # noqa: S607
        assert done.returncode == 2, (folder, done.stderr)
    assert not (REPO / "secrets").exists() and list(volume.iterdir()) == []


def _fakes(tmp_path: Path) -> tuple[dict[str, str], Path]:
    """docker and uv stand-ins that log each call; openssl, git and the rest are the real ones."""
    bin_dir, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(
        f'#!/bin/sh\necho "docker $*" >> {log}\ncase "$*" in *passwd*) echo \'$6$salt$hash\' ;; esac\nexit 0\n'
    )
    (bin_dir / "uv").write_text(
        f'#!/bin/sh\necho "uv $* key=${{SDLC_GATEWAY_ADMIN_KEY:+set}}" >> {log}\n'
        'case "$*" in *--admin-url*) [ -n "$FAKE_PROVISION_FAILS" ] && exit 1 ;; esac\nexit 0\n'
    )
    for tool in ("docker", "uv"):
        (bin_dir / tool).chmod(0o755)
    (tmp_path / ".aws").mkdir()
    (tmp_path / ".aws" / "credentials").write_text("[sdlc-harness-dev]\naws_access_key_id = AKIDEXAMPLE\n")
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "SDLC_SECRETS_DIR": str(tmp_path / "secrets"),
        "SDLC_AGENTCORE_GATEWAY_URL": "https://example.invalid",
        "SDLC_BROKER_RUN_CEILING_USD": "5",
    }
    return env, log


def test_up_renders_starts_the_gateway_provisions_it_then_starts_the_broker(tmp_path: Path) -> None:
    """D-94, ADR-0015 decision 7: the config is rendered before the gateway starts (from `SDLC_PLATFORM_DIR`'s squads,
    owner 2027-01-01); once it is up, the servers and teams are provisioned and the broker's scoped key minted or
    kept, the master key handed to that one call only; then the broker starts with the key. The worker's broker
    credential is made once, and the broker gets only its sha256."""
    import hashlib

    env, log = _fakes(tmp_path)
    env["SDLC_PLATFORM_DIR"] = str(tmp_path / "platform")
    done = subprocess.run(["bash", str(UP)], capture_output=True, text=True, env=env, check=False, timeout=60)  # noqa: S607
    assert done.returncode == 0, done.stderr
    calls = [c for c in log.read_text().splitlines() if c.startswith("uv ") or " compose up " in c]
    assert len(calls) == 4, calls
    render, gateway, provision, broker = calls
    assert "sdlc_worker.gateway_config" in render and "--admin-url" not in render and render.endswith("key=")
    assert f"--platform {tmp_path / 'platform'}" in render and "--mcp" in render
    assert gateway.split()[-1] == "gateway" and "key-broker" not in gateway
    secrets_dir = tmp_path / "secrets"
    assert (
        "--admin-url http://127.0.0.1:4000" in provision and f"--broker-key {secrets_dir / 'broker-key'}" in provision
    )
    assert provision.endswith("key=set")
    assert broker.split()[-1] == "key-broker"
    credential = (secrets_dir / "broker-credential").read_text().strip()
    assert len(credential) == 48 and (secrets_dir / "broker-credential").stat().st_mode & 0o777 == 0o600
    held = (secrets_dir / "broker-credential.hash").read_text().strip()
    assert held == hashlib.sha256(credential.encode()).hexdigest()
    # the broker's secret reader refuses a file others may read
    assert (secrets_dir / "broker-credential.hash").stat().st_mode & 0o777 == 0o600
    assert credential not in done.stdout + done.stderr


def test_a_failed_provisioning_leaves_no_broker_serving_the_old_teams(tmp_path: Path) -> None:
    """Security review 2027-01-01: the broker holds the teams it read at its start. It is stopped before the render, so
    a provisioning that fails leaves no broker minting for a squad, model or tool the new render took away."""
    env, log = _fakes(tmp_path)
    env["FAKE_PROVISION_FAILS"] = "1"
    done = subprocess.run(["bash", str(UP)], capture_output=True, text=True, env=env, check=False, timeout=60)  # noqa: S607
    assert done.returncode != 0
    calls = log.read_text().splitlines()
    stops = [i for i, c in enumerate(calls) if c.startswith("docker compose stop") and c.split()[-1] == "key-broker"]
    renders = [i for i, c in enumerate(calls) if c.startswith("uv ")]
    assert stops and renders and stops[0] < renders[0], calls
    assert not any(" compose up " in c and "key-broker" in c for c in calls), calls


def test_up_without_a_platform_renders_no_team_and_down_needs_no_ceiling(tmp_path: Path) -> None:
    """Owner 2027-01-01: without `SDLC_PLATFORM_DIR` no team is rendered, so the broker refuses every key. Stopping the
    stack needs neither the router's URL nor the ceiling."""
    env, log = _fakes(tmp_path)
    done = subprocess.run(["bash", str(UP)], capture_output=True, text=True, env=env, check=False, timeout=60)  # noqa: S607
    assert done.returncode == 0, done.stderr
    assert all("--platform" not in c for c in log.read_text().splitlines() if c.startswith("uv "))
    for key in ("SDLC_AGENTCORE_GATEWAY_URL", "SDLC_BROKER_RUN_CEILING_USD"):
        env.pop(key)
    down = subprocess.run(["bash", str(UP), "down"], capture_output=True, text=True, env=env, check=False, timeout=60)  # noqa: S607
    assert down.returncode == 0, down.stderr
