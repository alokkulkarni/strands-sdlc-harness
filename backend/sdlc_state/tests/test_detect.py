"""The module finder (REQ-ORC-010; carried owner decision 44, DEV-199).

Ported from sdlc-harness `21adf8c` `packages/cli/test/detect.test.ts`, `edges.test.ts` (170) and `review.test.ts`
(200), as library cases: D-51 lists no `sdlc detect` command, so each `harness detect --json` case asserts `detect()`'s
modules and stacks. Not ported: detect.test.ts 32's printed table and 85's readable table (the command's output; 32's
module half is `test_one_module_at_the_root_and_none_in_an_empty_repository`, 85's is the 44 case's monorepo).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from scratch import IDENTITY, configure, git, put
from sdlc_state.detect import CODERS, Module, detect
from test_diagram_export import promptly


def scratch(tmp_path: Path) -> Path:
    """A fresh repository on main with one commit (upstream's `scratchRepo`)."""
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    configure(repo, "Test", "test@example.invalid")
    put(repo, "README.md", "# product\n")
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: initial")
    return repo


def monorepo(tmp_path: Path) -> Path:
    repo = scratch(tmp_path)
    put(repo, "services/api/pom.xml", "<project/>\n")
    put(repo, "services/billing/Billing.csproj", "<Project/>\n")
    put(repo, "ios/Package.swift", "// swift-tools-version:5.9\n")
    put(repo, "android/app/build.gradle.kts", 'plugins { id("com.android.application") }\n')
    put(repo, "libs/gradle-lib/build.gradle", "apply plugin: 'java-library'\n")
    put(repo, "web/package.json", json.dumps({"dependencies": {"react": "18.3.1"}}))
    put(repo, "mobile-rn/package.json", json.dumps({"dependencies": {"react-native": "0.76.0", "react": "18.3.1"}}))
    put(repo, "app/pubspec.yaml", "name: app\n")
    put(repo, "tools/scripts/package.json", json.dumps({"devDependencies": {"tsx": "4.0.0"}}))
    put(repo, "web/node_modules/left-pad/package.json", json.dumps({"dependencies": {"react": "1"}}))
    put(repo, "build/generated/pom.xml", "<project/>\n")
    return repo


WEB = Module("web", "package.json", "react", "react-engineer")


# detect.test.ts 32 and 91 (their module halves; the printed table is the command's)
def test_one_module_at_the_root_and_none_in_an_empty_repository(tmp_path: Path) -> None:
    repo = scratch(tmp_path / "a")
    put(repo, "pom.xml", "<project/>\n")
    found = detect(repo)
    assert found.modules == [Module(".", "pom.xml", "java", "java-engineer")]
    assert found.stacks == ["java"]
    empty = detect(scratch(tmp_path / "b"))
    assert (empty.modules, empty.stacks) == ([], [])


# detect.test.ts 44 (and 85's module half)
def test_maps_each_marker_to_its_stack_and_coder_ignoring_dependency_and_build_folders(tmp_path: Path) -> None:
    found = detect(monorepo(tmp_path))
    assert found.modules == [
        Module("android/app", "build.gradle.kts", "kotlin", "kotlin-engineer"),
        Module("app", "pubspec.yaml", "flutter", "flutter-engineer"),
        Module("ios", "Package.swift", "swift", "swift-engineer"),
        Module("libs/gradle-lib", "build.gradle", "java", "java-engineer"),
        Module("mobile-rn", "package.json", "react-native", "react-native-engineer"),
        Module("services/api", "pom.xml", "java", "java-engineer"),
        Module("services/billing", "Billing.csproj", "dotnet", "dotnet-engineer"),
        Module("tools/scripts", "package.json", "other", None),
        WEB,
    ]
    assert found.stacks == ["dotnet", "flutter", "java", "kotlin", "react", "react-native", "swift"]


# detect.test.ts 104
def test_skips_a_linked_worktree_a_nested_clone_and_a_submodule_like_git_file(tmp_path: Path) -> None:
    repo = scratch(tmp_path)
    put(repo, ".gitignore", ".claude/worktrees/\n")
    put(repo, "web/package.json", json.dumps({"dependencies": {"react": "18.3.1"}}))
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: web")
    git(repo, "branch", "worktree-agent-x")
    git(repo, "worktree", "add", "-q", str(repo / ".claude/worktrees/agent-x"), "worktree-agent-x")
    put(repo, ".claude/worktrees/agent-x/api/pom.xml", "<project/>\n")
    # a nested clone (its own .git directory) and a submodule-like checkout (a .git file)
    (repo / "third_party/lib/.git").mkdir(parents=True)
    put(repo, "third_party/lib/pom.xml", "<project/>\n")
    put(repo, "modules/sub/.git", "gitdir: ../../.git/modules/sub\n")
    put(repo, "modules/sub/Package.swift", "// swift-tools-version:5.9\n")
    found = detect(repo)
    assert found.modules == [WEB]
    assert found.stacks == ["react"]


# detect.test.ts 126
def test_run_inside_a_linked_worktree_it_reads_that_checkouts_own_modules(tmp_path: Path) -> None:
    repo = scratch(tmp_path)
    put(repo, "web/package.json", json.dumps({"dependencies": {"react": "18.3.1"}}))
    git(repo, "add", "-A")
    git(repo, *IDENTITY, "commit", "-q", "-m", "chore: web")
    git(repo, "branch", "worktree-agent-y")
    worktree = repo / ".claude/worktrees/agent-y"
    git(repo, "worktree", "add", "-q", str(worktree), "worktree-agent-y")
    assert detect(worktree).modules == [WEB]


# edges.test.ts 170
def test_copes_with_broken_package_json_files_and_broken_links(tmp_path: Path) -> None:
    repo = scratch(tmp_path)
    put(repo, "svc/package.json", "{ not json")
    os.symlink(repo / "missing", repo / "dangling")
    os.symlink(repo, repo / "svc/loop")
    assert detect(repo).modules == [Module("svc", "package.json", "other", None)]


# review.test.ts 200
def test_does_not_count_the_native_android_and_ios_folders_of_react_native_or_flutter_apps(tmp_path: Path) -> None:
    repo = scratch(tmp_path)
    put(repo, "app/pubspec.yaml", "name: app\n")
    put(repo, "app/android/app/build.gradle", 'apply plugin: "com.android.application"\n')
    put(repo, "rn/package.json", json.dumps({"dependencies": {"react-native": "1"}}))
    put(repo, "rn/android/app/build.gradle.kts", 'plugins { id("com.android.application") }\n')
    assert detect(repo).stacks == ["flutter", "react-native"]


# Beyond upstream's cases: a package.json that is not an object, or whose dependencies are not one, is "other"; a
# package.json directory beside an android/ folder is no React Native app, so android/ is walked.
def test_odd_package_json_files_are_other(tmp_path: Path) -> None:
    repo = scratch(tmp_path)
    put(repo, "a/package.json", "[]")
    put(repo, "b/package.json", json.dumps({"dependencies": ["react"]}))
    (repo / "c/package.json").mkdir(parents=True)
    put(repo, "c/android/build.gradle", "apply plugin: 'java'\n")
    found = detect(repo)
    assert found.modules == [
        Module("a", "package.json", "other", None),
        Module("b", "package.json", "other", None),
        Module("c/android", "build.gradle", "java", "java-engineer"),
    ]


# Beyond upstream's cases (fails closed): a marker is read only when it is a regular file of at most 1 MiB, so a FIFO
# never blocks the finder and a link never reads outside the repository
def test_reads_a_marker_only_when_it_is_a_small_regular_file(tmp_path: Path) -> None:
    repo = scratch(tmp_path)
    (repo / "fifo").mkdir()
    os.mkfifo(repo / "fifo/package.json")
    put(repo, "big/package.json", json.dumps({"dependencies": {"react": "1"}, "pad": "x" * (1 << 20)}))
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"dependencies": {"react-native": "1"}}))
    (repo / "app").mkdir()
    os.symlink(outside, repo / "app/package.json")
    put(repo, "app/android/build.gradle", 'apply plugin: "com.android.application"\n')
    with promptly():
        found = detect(repo)
    assert found.modules == [
        Module("app/android", "build.gradle", "kotlin", CODERS["kotlin"]),
        Module("big", "package.json", "other", None),
        Module("fifo", "package.json", "other", None),
    ]


def test_a_package_json_nested_too_deep_to_read_is_other(tmp_path: Path) -> None:
    # a committed file is data: JSON nested past the reader's depth is "not JSON", never a crash
    repo = scratch(tmp_path)
    put(repo, "web/package.json", "[" * 100_000 + "]" * 100_000)
    assert detect(repo).modules == [Module("web", "package.json", "other", None)]
