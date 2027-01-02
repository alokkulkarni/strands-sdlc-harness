"""The build host image's files (SDD §6.5, REQ-RUN-005; D-89, D-100), read without Docker. The image is M07's stand-in
for a macOS build host: a Linux sshd container whose `adminUser` may run only the host's helper, `sdlc-runuser`, which
creates and removes one user and folder per run. Its behaviour on a real daemon is `test_build_host_docker.py`'s."""

from __future__ import annotations

import re
from pathlib import Path

from test_runner_image import ROOT, versions

HOST = ROOT / "docker" / "build-host"
DOCKERFILE = HOST / "Dockerfile"
HELPER = HOST / "sdlc-runuser"
SSHD = HOST / "sshd_config"
HELPER_PATH = "/usr/local/sbin/sdlc-runuser"


def lines(path: Path) -> list[str]:
    """The file's instructions or settings, comments dropped and continued lines joined."""
    text = re.sub(r"\\\n\s*", " ", path.read_text(encoding="utf-8"))
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def test_the_image_is_the_runners_pinned_ubuntu_with_apt_from_the_dated_snapshot() -> None:
    body = lines(DOCKERFILE)
    assert body[0] == "ARG UBUNTU_IMAGE" and "FROM ${UBUNTU_IMAGE}" in body
    assert not any(re.match(r"ARG (UBUNTU_IMAGE|UBUNTU_SNAPSHOT|ADMIN_USER)=", line) for line in body)  # no defaults
    installs = [line for line in body if "apt-install.sh" in line and line.startswith("RUN")]
    assert installs and all('"${UBUNTU_SNAPSHOT}"' in line for line in installs)
    assert not any("apt-get install" in line for line in body)  # every package from the snapshot
    assert "UBUNTU_IMAGE" in versions() and "UBUNTU_SNAPSHOT" in versions()
    # git for the run user's `git status` on its read-only copy, as a Mac's command line tools give it
    assert any(" git " in f"{line} " for line in installs)


def test_the_admin_may_sudo_only_the_helper_without_a_password() -> None:
    body = DOCKERFILE.read_text(encoding="utf-8")
    sudoers = re.findall(r"ALL=\(root\) NOPASSWD: ([^\s'\"]+)", body)
    assert sudoers == [HELPER_PATH]
    assert "ALL=(ALL)" not in body and "%sudo" not in body and "usermod -aG sudo" not in body


def test_sshd_takes_keys_only_and_forwards_nothing() -> None:
    settings = {line.split()[0].lower(): " ".join(line.split()[1:]) for line in lines(SSHD)}
    assert settings["passwordauthentication"] == "no"
    assert settings["kbdinteractiveauthentication"] == "no"
    assert settings["permitrootlogin"] == "no"
    assert settings["authenticationmethods"] == "publickey"
    assert settings["permituserenvironment"] == "no"
    for forward in ("allowtcpforwarding", "allowagentforwarding", "allowstreamlocalforwarding", "x11forwarding"):
        assert settings[forward] == "no", forward
    assert settings["permittunnel"] == "no"
    assert settings["allowgroups"].split() == ["sdlc-admin", "sdlc-run"]
    # keys in a root-owned folder outside every home, so no user can add one (commit security review of 31c7e79)
    assert settings["authorizedkeysfile"] == "/etc/ssh/authorized_keys/%u"
    assert "pam_umask.so umask=0077" in DOCKERFILE.read_text(encoding="utf-8")  # a run user's files are its own


def test_the_helper_names_a_run_user_from_the_run_id_and_refuses_any_other_name() -> None:
    body = HELPER.read_text(encoding="utf-8")
    assert body.startswith("#!/bin/bash\n") and "set -euo pipefail" in body
    # the user is derived, never passed: a fixed prefix and a hash of the run ID, within Linux's 32 characters
    assert "sdlc-r-" in body and "sha256sum" in body
    assert "^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$" in body  # the run record's RUN_ID
    for verb in ("user", "create", "copy-in", "copy-back", "kill", "remove"):
        assert re.search(rf"^\s*{re.escape(verb)}\)", body, re.MULTILINE), verb


def test_the_per_run_mode_makes_host_keys_and_starts_no_listening_sshd() -> None:
    """D-101: a per-run host is reached only through `docker exec … sshd -i`; it needs host keys and sshd's privilege
    separation folder, and neither the admin's key nor a daemon on a port."""
    body = (HOST / "entrypoint.sh").read_text(encoding="utf-8")
    per_run = body[body.index('"per-run"') : body.index("\nfi\n", body.index('"per-run"'))]
    assert "ssh-keygen -A" in per_run and "install -d -m 0755 /run/sshd" in per_run
    assert "exec sleep infinity" in per_run
    assert "sshd -D" not in per_run and "build-host-admin.pub" not in per_run
