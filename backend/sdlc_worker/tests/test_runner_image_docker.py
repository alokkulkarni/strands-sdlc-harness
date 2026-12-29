"""The runner image under the worker's real run flags (SDD §6.5, §6.8; D-71; REQ-RUN-004), on a real Docker daemon.
Marked `docker`: local only (owner, 2026-12-23). The image is built once for the module with docker/runner/build.sh,
so a cached build is quick. Ported from sdlc-harness 21adf8c's docker/test/smoke.sh where its checks have a
counterpart here: each tool reports its pinned version, the runner is not root, the code-intel MCP server answers,
and the image holds no credential or agent CLI."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from sdlc_worker.container import RunContainer, Toolchain
from test_container_docker import egress, make, proxy, sh  # noqa: F401 - the module's egress proxy fixtures
from test_runner_image import ROOT, jdks, versions

pytestmark = pytest.mark.docker

TAG = "sdlc-runner:test"


@pytest.fixture(scope="module")
def image() -> str:
    subprocess.run([str(ROOT / "docker" / "runner" / "build.sh"), TAG, "--quiet"], check=True, capture_output=True)
    return TAG


@pytest.fixture
def run(tmp_path: Path, proxy: str, image: str) -> Iterator[RunContainer]:  # noqa: F811 - proxy is the fixture
    container = make(tmp_path, proxy, image=image)
    container.start()
    yield container
    container.remove()


def out(container: RunContainer, command: str) -> str:
    done = sh(container, command)
    assert done.returncode == 0, (command, done.stdout, done.stderr)
    return done.stdout + done.stderr


def test_the_run_user_works_in_the_workspace_with_its_home_on_the_tmpfs(run: RunContainer) -> None:
    expected = ["10001", "10001", "/workspace", "/tmp"]  # noqa: S108 - the container's own tmpfs
    assert out(run, "id -u; id -g; pwd; echo $HOME; touch $HOME/x").split() == expected


def test_the_default_toolchain_is_temurin_21_with_maven_and_no_gradle_on_the_path(run: RunContainer) -> None:
    java = out(run, "java -version")
    assert "Temurin" in java and f'"{versions()["TEMURIN_21_VERSION"].split("_")[0].rsplit(".", 1)[0]}' in java
    maven = out(run, "mvn -v")
    assert f"Apache Maven {versions()['MAVEN_VERSION']}" in maven and "/opt/java/temurin-21" in maven
    assert sh(run, "command -v gradle").returncode != 0


@pytest.mark.parametrize("major", jdks())
def test_every_jdk_a_repository_may_name_runs_from_its_home(run: RunContainer, major: int) -> None:
    pinned = versions()[f"TEMURIN_{major}_VERSION"].split("_")[0]
    java = out(run, f"/opt/java/temurin-{major}/bin/java -version")
    assert "Temurin" in java and pinned.rsplit(".", 1)[0] in java, java


def test_gradle_runs_under_the_read_only_root_with_its_home_on_the_tmpfs(run: RunContainer) -> None:
    gradle = out(run, "/opt/gradle/bin/gradle --version --offline --no-daemon")
    assert f"Gradle {versions()['GRADLE_VERSION']}" in gradle


def test_git_and_node_are_there(run: RunContainer) -> None:
    assert out(run, "git --version").startswith("git version 2.")
    assert out(run, "node --version").startswith("v22.")


def test_the_code_intel_mcp_server_answers_over_docker_exec(run: RunContainer) -> None:
    """SDD §6.8: the runtime starts the registry's command with `docker exec -i` as the run user."""
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    done = subprocess.run(
        ["docker", "exec", "-i", run.name, "harness-code-intel-mcp"],  # noqa: S607
        input="".join(json.dumps(m) + "\n" for m in messages),
        capture_output=True,
        text=True,
        timeout=60,
    )
    replies = {r["id"]: r for r in map(json.loads, done.stdout.splitlines()) if "id" in r}
    assert replies[1]["result"]["serverInfo"]["name"], done.stderr
    names = {tool["name"] for tool in replies[2]["result"]["tools"]}
    assert {"search_symbols", "get_symbol", "callers", "cite"} <= names


def test_the_maven_wrapper_fetches_the_zip_its_checksum_pins_through_the_proxy(
    run: RunContainer, tmp_path: Path
) -> None:
    """Owner 2026-12-28 (the Java eval's dry run): with unzip and curl in the image, mvnw takes the zip it pins, not
    the tar.gz it falls back to, through https_proxy; without them the checksum never matched."""
    fixture = ROOT / "evals" / "fixtures" / "sample-java-service"
    shutil.copy2(fixture / "mvnw", tmp_path / "worktree" / "mvnw")
    shutil.copytree(fixture / ".mvn", tmp_path / "worktree" / ".mvn")
    pinned = re.search(r"apache-maven-(\S+)-bin\.zip", (fixture / ".mvn/wrapper/maven-wrapper.properties").read_text())
    assert pinned is not None and f"Apache Maven {pinned.group(1)}" in out(run, "./mvnw -B -v")


def test_maven_resolves_an_artifact_from_central_through_the_proxy(run: RunContainer) -> None:
    """Owner 2026-12-28: Maven's resolver ignores https_proxy and the JVM's proxy properties; the image's settings
    file names the egress proxy, through MAVEN_ARGS, for mvn and every wrapper's Maven alike."""
    get = "mvn -B -q dependency:get -Dartifact=org.slf4j:slf4j-api:2.0.16 -Dtransitive=false"
    got = out(run, f"{get} && ls $HOME/.m2/repository/org/slf4j/slf4j-api/2.0.16")
    assert "slf4j-api-2.0.16.jar" in got


def test_the_image_holds_no_credential_and_no_github_or_agent_cli(run: RunContainer) -> None:
    for command in ("gh", "claude", "copilot", "docker", "sudo"):
        assert sh(run, f"command -v {command}").returncode != 0, command
    env = out(run, "env")
    credential = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|ACCESS_KEY|PRIVATE_KEY|AUTH)", re.IGNORECASE)
    assert not [line for line in env.splitlines() if credential.search(line.split("=", 1)[0])]
    assert sh(run, "ls -A /tmp/.ssh /tmp/.gitconfig /tmp/.git-credentials /tmp/.m2/settings.xml").returncode != 0


def test_a_jdk_whose_archive_is_not_its_pin_fails_the_build() -> None:
    """Security review of 6d6f2fd: a mismatched checksum must end the build, not only print a warning."""
    machine = subprocess.run(["docker", "info", "--format", "{{.Architecture}}"], capture_output=True, text=True)  # noqa: S607
    arch = {"aarch64": "ARM64", "arm64": "ARM64", "x86_64": "AMD64", "amd64": "AMD64"}[machine.stdout.strip()]
    done = subprocess.run(
        [
            str(ROOT / "docker" / "runner" / "build.sh"),
            "sdlc-runner:bad-pin",
            "--target",
            "jvm",
            "--build-arg",
            f"TEMURIN_17_SHA256_{arch}={'0' * 64}",
        ],
        capture_output=True,
        text=True,
    )
    assert done.returncode != 0
    assert "is not the pinned " + "0" * 64 in done.stdout + done.stderr


def test_a_repositorys_jdk_17_and_gradle_are_the_ones_the_run_finds(tmp_path: Path, proxy: str, image: str) -> None:  # noqa: F811
    """D-71: the worker's toolchain env picks the JDK and build tool out of the image's pinned set."""
    container = make(tmp_path, proxy, image=image, toolchain=Toolchain(17, "gradle"))
    container.start()
    try:
        assert 'version "17.' in out(container, "java -version")
        assert out(container, "command -v gradle").strip() == "/opt/gradle/bin/gradle"
        assert sh(container, "command -v mvn").returncode != 0
    finally:
        container.remove()


def test_apt_in_the_image_reads_only_the_pinned_snapshot(run: RunContainer) -> None:
    """docker.test.mjs :294: every apt source names the snapshot versions.env pins, and no other archive."""
    sources = out(run, "cat /etc/apt/sources.list.d/*.sources /etc/apt/sources.list 2>/dev/null; true")
    uris = set(re.findall(r"^URIs:\s*(\S+)", sources, flags=re.MULTILINE))
    uris |= set(re.findall(r"^deb\s+(?:\[[^]]*\]\s+)?(\S+)", sources, flags=re.MULTILINE))
    assert uris == {f"https://snapshot.ubuntu.com/ubuntu/{versions()['UBUNTU_SNAPSHOT']}/"}
