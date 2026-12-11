#!/usr/bin/env bash
# Starts the M01 gateway. Writes .env (random keys) once, and at each start a credentials file holding only
# the sdlc-harness-dev profile, 0600 in a fresh 0700 folder from mktemp; prints no secret.
# Usage: spikes/gateway/up.sh [down]
set -euo pipefail
cd "$(dirname "$0")"
umask 077
old="$(sed -n 's/^M01_AWS_CREDENTIALS_FILE=//p' .env 2>/dev/null || true)"
cleanup_old() { [[ -n "$old" && -f "$old" && ! -L "$old" ]] && rm -f "$old" && rmdir "$(dirname "$old")" 2>/dev/null || true; }
if [[ "${1:-}" == "down" ]]; then docker compose down -v; cleanup_old; exit 0; fi
if [[ ! -f .env ]]; then
  printf 'LITELLM_MASTER_KEY=sk-%s\nPOSTGRES_PASSWORD=%s\nM01_AWS_CREDENTIALS_FILE=\n' \
    "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > .env
fi
cleanup_old
dir="$(mktemp -d)"            # 0700, unpredictable name
creds="$dir/credentials"
[[ -e "$creds" || -L "$creds" ]] && { echo "refusing: $creds exists" >&2; exit 1; }
awk '/^\[/{keep=($0=="[sdlc-harness-dev]")} keep' "$HOME/.aws/credentials" > "$creds"   # 0600 by umask
grep -q '^\[sdlc-harness-dev\]' "$creds" || { echo "profile sdlc-harness-dev not found" >&2; rm -rf "$dir"; exit 1; }
sed -i.bak "s#^M01_AWS_CREDENTIALS_FILE=.*#M01_AWS_CREDENTIALS_FILE=$creds#" .env && rm -f .env.bak
docker compose up -d --wait --force-recreate gateway agentcore-signer
echo "gateway up on http://127.0.0.1:4000 (master key in spikes/gateway/.env)"
