#!/usr/bin/env bash
# Starts the M01 gateway. Writes .env (random keys) once, and a credentials file holding only the
# sdlc-harness-dev profile outside the repo; prints no secret. Usage: spikes/gateway/up.sh [down]
set -euo pipefail
cd "$(dirname "$0")"
creds="${M01_AWS_CREDENTIALS_FILE:-${TMPDIR:-/tmp}/m01-gateway-aws-credentials}"
if [[ "${1:-}" == "down" ]]; then docker compose down -v; rm -f "$creds"; exit 0; fi
umask 077
if [[ ! -f .env ]]; then
  printf 'LITELLM_MASTER_KEY=sk-%s\nPOSTGRES_PASSWORD=%s\nM01_AWS_CREDENTIALS_FILE=%s\n' \
    "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" "$creds" > .env
fi
awk '/^\[/{keep=($0=="[sdlc-harness-dev]")} keep' "$HOME/.aws/credentials" > "$creds"
grep -q '^\[sdlc-harness-dev\]' "$creds" || { echo "profile sdlc-harness-dev not found" >&2; exit 1; }
chmod 0644 "$creds"  # read by the container's user; the file stays in a private temp folder
docker compose up -d --wait
echo "gateway up on http://127.0.0.1:4000 (master key in spikes/gateway/.env)"
