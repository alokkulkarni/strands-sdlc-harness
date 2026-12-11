#!/usr/bin/env bash
# S-11: build the spike's run image with code-intel from the sdlc-harness clone at the pinned commit.
# Usage: spikes/code_intel/build.sh <path to the sdlc-harness clone>
# Reads the clone with `git archive` only (never changes it); nothing carried is committed here (that is M03).
set -euo pipefail
clone=${1:?path to the sdlc-harness clone}
here=$(cd "$(dirname "$0")" && pwd)
ctx=$(mktemp -d); trap 'rm -rf "$ctx"' EXIT
mkdir "$ctx/src"
git -C "$clone" archive 21adf8c package.json pnpm-workspace.yaml pnpm-lock.yaml tsconfig.base.json packages fixtures/mock-jira-mcp \
  | tar -x -C "$ctx/src"
cp "$here/Dockerfile" "$here/extract.mjs" "$ctx/"
docker build -q -t m01-code-intel:21adf8c "$ctx"
