#!/usr/bin/env bash
# Builds the build host image (SDD §6.5, D-89, D-100) with the base image and apt snapshot of docker/versions.env and
# the host's admin user, for this machine's architecture. The context is the repository root; the Dockerfile's own
# .dockerignore keeps it to what the image needs.
# Usage: docker/build-host/build.sh <tag> <admin user> [docker buildx build options...]
set -euo pipefail
cd "$(dirname "$0")/../.."
[ $# -ge 2 ] || { echo "usage: docker/build-host/build.sh <tag> <admin user> [buildx options]" >&2; exit 2; }
tag="$1" admin="$2"
shift 2
args=()
while IFS='=' read -r name value; do
  case "$name" in UBUNTU_IMAGE|UBUNTU_SNAPSHOT) args+=(--build-arg "$name=$value") ;; esac
done < docker/versions.env
exec docker buildx build --load --tag "$tag" "${args[@]}" --build-arg "ADMIN_USER=$admin" \
  --file docker/build-host/Dockerfile "$@" .
