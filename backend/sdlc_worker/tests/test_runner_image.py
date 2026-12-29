"""The runner image's pins (SDD §6.5, carried SH-ADR-0010, NFR-011; D-71), read from its files: no Docker needed.
The image itself, under the worker's real run flags, is `test_runner_image_docker.py`'s."""

from __future__ import annotations

import re
import typing
from pathlib import Path

from sdlc_core.schemas.platform import Java

ROOT = Path(__file__).resolve().parents[3]
VERSIONS = ROOT / "docker" / "versions.env"
DOCKERFILE = ROOT / "docker" / "runner" / "Dockerfile"
FETCH = ROOT / "docker" / "runner" / "fetch-jvm.sh"


def versions() -> dict[str, str]:
    lines = VERSIONS.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def jdks() -> list[int]:
    """The JDK majors the platform schema lets a repository name (D-71)."""
    majors = [int(major) for major in typing.get_args(Java.model_fields["version"].annotation)]
    assert majors, "no JDK major in the platform schema"  # a parametrized test over none would only be skipped
    return majors


def test_every_base_image_is_pinned_by_its_index_digest_and_apt_by_a_dated_snapshot() -> None:
    pins = versions()
    for name in ("UBUNTU_IMAGE", "NODE_IMAGE"):
        assert re.fullmatch(r"[a-z0-9./-]+:[\w.-]+@sha256:[0-9a-f]{64}", pins[name]), name
    assert re.fullmatch(r"\d{8}T\d{6}Z", pins["UBUNTU_SNAPSHOT"])


def test_every_jdk_a_repository_may_name_is_pinned_with_a_checksum_per_architecture() -> None:
    pins = versions()
    for major in jdks():
        assert re.fullmatch(rf"{major}\.[\d.]+_\d+", pins[f"TEMURIN_{major}_VERSION"]), major
        for arch in ("AMD64", "ARM64"):
            assert re.fullmatch(r"[0-9a-f]{64}", pins[f"TEMURIN_{major}_SHA256_{arch}"]), (major, arch)
    assert f"for major in {' '.join(map(str, jdks()))}; do" in FETCH.read_text(encoding="utf-8")


def test_maven_and_gradle_are_pinned_with_their_published_checksums() -> None:
    pins = versions()
    assert re.fullmatch(r"3\.\d+\.\d+", pins["MAVEN_VERSION"]) and re.fullmatch(r"[0-9a-f]{128}", pins["MAVEN_SHA512"])
    assert re.fullmatch(r"\d+\.\d+(\.\d+)?", pins["GRADLE_VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", pins["GRADLE_SHA256"])


def test_the_dockerfile_declares_no_version_of_its_own_and_takes_each_pin() -> None:
    """Carried SH-ADR-0010: the versions are declared once. Every ARG is bare, and each pin is one the Dockerfile
    reads, so a pin cannot drift from what is built."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    args = re.findall(r"^ARG (\S+)$", text, flags=re.MULTILINE)
    assert not re.search(r"^ARG \S+=", text, flags=re.MULTILINE)
    assert set(versions()) <= set(args)


def test_the_image_holds_no_github_or_agent_cli_and_runs_as_the_run_user() -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    instructions = " ".join(line for line in text.lower().splitlines() if not line.lstrip().startswith("#"))
    for absent in (" gh ", "claude", "copilot", "github-cli"):
        assert absent not in instructions, absent
    assert text.rstrip().splitlines()[-2:] == ["USER 10001:10001", "WORKDIR /workspace"]


def test_every_shell_the_image_builds_with_stops_at_the_first_failure() -> None:
    """Security review of 6d6f2fd: a checksum check inside an `&&` list did not stop bash, so a mismatched archive
    was unpacked. The fetch script and every bash stage run with errexit."""
    assert FETCH.read_text(encoding="utf-8").splitlines()[:8].count("set -euo pipefail") == 1
    shells = re.findall(r"^SHELL (.+)$", DOCKERFILE.read_text(encoding="utf-8"), flags=re.MULTILINE)
    assert shells and all(shell == '["/bin/bash", "-euo", "pipefail", "-c"]' for shell in shells)


def test_the_build_context_is_only_what_the_image_builds_from() -> None:
    """docker.test.mjs :243: local state and dependencies stay out of the context. Here an allowlist: everything is
    ignored but the code-intel sources, the TypeScript base config and the image's own scripts."""
    lines = [
        line
        for line in (DOCKERFILE.parent / "Dockerfile.dockerignore").read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#")
    ]
    assert lines[0] == "*"
    kept = {line[1:] for line in lines if line.startswith("!")}
    assert kept == {
        "mcp/code-intel/",
        "tsconfig.base.json",
        "docker/runner/code-intel-extract.mjs",
        "docker/runner/apt-install.sh",
        "docker/runner/fetch-jvm.sh",
        "docker/runner/maven-settings.xml",
    }
    assert {"mcp/code-intel/node_modules/", "mcp/code-intel/dist/"} <= {line for line in lines if "!" not in line}


def test_maven_takes_the_images_settings_naming_the_egress_proxy_the_worker_sets() -> None:
    """Owner 2026-12-28 (the Java eval's dry run): Maven's resolver reads no proxy from the environment, so the image
    gives it a global settings file through MAVEN_ARGS; its host and port are the worker's proxy alias and port."""
    from sdlc_worker.container import PROXY_ALIAS, PROXY_PORT

    settings = (DOCKERFILE.parent / "maven-settings.xml").read_text(encoding="utf-8")
    proxies = re.findall(r"<protocol>(\w+)</protocol>\s*<host>([^<]+)</host>\s*<port>(\d+)</port>", settings)
    assert proxies == [("https", PROXY_ALIAS, str(PROXY_PORT))]  # every registry it may reach is https
    # it replaces the distribution's global settings, so it keeps their blocker of external http repositories
    blocker = re.search(r"<mirror>\s*<id>maven-default-http-blocker</id>(.*?)</mirror>", settings, re.DOTALL)
    assert blocker is not None and "<mirrorOf>external:http:*</mirrorOf>" in blocker.group(1)
    assert "<blocked>true</blocked>" in blocker.group(1)
    assert not re.search(r"<(username|password)>", settings)  # the shell's port takes no credential
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    assert "COPY docker/runner/maven-settings.xml /etc/sdlc/maven-settings.xml" in dockerfile
    assert "MAVEN_ARGS=--global-settings=/etc/sdlc/maven-settings.xml" in dockerfile
    assert re.search(r'apt-install "\$\{UBUNTU_SNAPSHOT\}" git curl unzip', dockerfile)  # mvnw's zip, via https_proxy
