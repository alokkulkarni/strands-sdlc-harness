#!/usr/bin/env bash
# Builds the runner image with the versions in docker/versions.env (carried SH-ADR-0010; SDD §6.5), for this machine's
# architecture. The context is the repository root; the Dockerfile's own .dockerignore keeps it to what the image needs.
# Usage: docker/runner/build.sh <tag> [docker buildx build options...]
set -euo pipefail
cd "$(dirname "$0")/../.."
[ $# -ge 1 ] || { echo "usage: docker/runner/build.sh <tag> [buildx options]" >&2; exit 2; }
tag="$1"
shift
args=()
while IFS='=' read -r name value; do
  [[ -z "$name" || "$name" == \#* ]] && continue
  args+=(--build-arg "$name=$value")
done < docker/versions.env
exec docker buildx build --load --tag "$tag" "${args[@]}" --file docker/runner/Dockerfile "$@" .
