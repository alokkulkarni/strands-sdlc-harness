"""The local stack's files, read without Docker (validator F-5, F-6): the egress proxy's config and allowlist (SDD
§6.5, §9.6), so CI checks what `test_container_docker.py` proves only where Docker runs. Ports the static half of
sdlc-harness `21adf8c` `docker/test/compose.test.mjs` (`file:line`)."""

from __future__ import annotations

import re
from pathlib import Path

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
