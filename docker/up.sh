#!/usr/bin/env bash
# Starts the local stack's gateway and egress proxy (SDD §13; modelled on spikes/gateway/up.sh). SDLC_SECRETS_DIR is an
# absolute 0700 folder outside every repository and the run volume (REQ-SEC-007). Once, it gets a random gateway admin
# key, database password and web-route password with its hash; at each start, the sdlc-harness-dev profile's AWS
# credentials, copied fresh, for the signer only. Prints no secret.
# Usage: SDLC_SECRETS_DIR=<folder> SDLC_AGENTCORE_GATEWAY_URL=<url> docker/up.sh [down]
set -euo pipefail
cd "$(dirname "$0")"
umask 077
: "${SDLC_SECRETS_DIR:?set it to the folder of the stack secrets (see .env.example)}"
case "$SDLC_SECRETS_DIR" in /*) ;; *) echo "SDLC_SECRETS_DIR must be absolute" >&2; exit 2 ;; esac
case "/$SDLC_SECRETS_DIR/" in */./* | */../*) echo "SDLC_SECRETS_DIR must name no . or .. part" >&2; exit 2 ;; esac
real() { # the path with its symlinks resolved, read from the deepest folder of it that exists
  local path="$1" rest=""
  while [[ ! -d "$path" ]]; do rest="/${path##*/}$rest"; path="${path%/*}"; path="${path:-/}"; done
  printf '%s%s\n' "$(cd "$path" && pwd -P)" "$rest"
}
secrets="$(real "$SDLC_SECRETS_DIR")"
repo="$(real "$(git rev-parse --show-toplevel)")"
case "$secrets/" in "$repo"/*) echo "SDLC_SECRETS_DIR must be outside the repository" >&2; exit 2 ;; esac
if [[ -n "${SDLC_RUN_VOLUME:-}" ]]; then # run containers mount the run volume: never a secret in it
  case "$secrets/" in "$(real "$SDLC_RUN_VOLUME")"/*) echo "SDLC_SECRETS_DIR must be outside the run volume" >&2; exit 2 ;; esac
fi
if [[ "${1:-}" == "down" ]]; then
  SDLC_AGENTCORE_GATEWAY_URL="${SDLC_AGENTCORE_GATEWAY_URL:-unused}" docker compose down
  rm -f "$SDLC_SECRETS_DIR/gateway-aws-credentials"
  exit 0
fi
: "${SDLC_AGENTCORE_GATEWAY_URL:?set it to the URL of the model router (see .env.example)}"

mkdir -p "$SDLC_SECRETS_DIR" && chmod 700 "$SDLC_SECRETS_DIR"
secret() { # fails closed: a value that cannot be generated is never written (security review 2026-12-29)
  local file="$SDLC_SECRETS_DIR/$1" value
  [[ -s "$file" ]] && return 0
  value="$(openssl rand -hex 24)" && [[ ${#value} -eq 48 ]] || { echo "could not generate $1" >&2; exit 1; }
  printf '%s%s\n' "${2:-}" "$value" > "$file.new" && mv -f "$file.new" "$file"
}
secret gateway-master-key sk- # LiteLLM's keys start sk-
secret gateway-db-password
secret web-route.password # the worker's web-route credential (M07 hands it to web_fetch); the proxy gets its hash
squid="$(sed -n 's/^    image: \(ubuntu\/squid:.*\)$/\1/p' compose.yaml)"
if [[ ! -s "$SDLC_SECRETS_DIR/web-route.passwd" ]]; then
  hash="$(docker run --rm -i --entrypoint openssl "$squid" passwd -6 -stdin < "$SDLC_SECRETS_DIR/web-route.password")"
  [[ "${hash:0:3}" == "\$6\$" ]] || { echo "could not hash the web route's password" >&2; exit 1; } # SHA-512 crypt
  printf 'worker:%s\n' "$hash" > "$SDLC_SECRETS_DIR/web-route.passwd"
  chmod 644 "$SDLC_SECRETS_DIR/web-route.passwd" # the squid user reads it; the folder stays 0700
fi
creds="$SDLC_SECRETS_DIR/gateway-aws-credentials"
awk '/^\[/{keep=($0=="[sdlc-harness-dev]")} keep' "$HOME/.aws/credentials" > "$creds.new"
grep -q '^\[sdlc-harness-dev\]' "$creds.new" || { echo "profile sdlc-harness-dev not found" >&2; rm -f "$creds.new"; exit 1; }
mv -f "$creds.new" "$creds"
docker compose up -d --wait --force-recreate otel-collector egress-proxy gateway-db agentcore-signer gateway
echo "gateway up on http://127.0.0.1:4000 (admin key in \$SDLC_SECRETS_DIR/gateway-master-key); egress proxy: sdlc-egress-proxy"
