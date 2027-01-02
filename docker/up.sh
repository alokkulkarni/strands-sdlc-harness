#!/usr/bin/env bash
# Starts the local stack's gateway, key broker and egress proxy (SDD §13). SDLC_SECRETS_DIR is an absolute 0700 folder
# outside every repository and the run volume (REQ-SEC-007). Once, it gets a random gateway admin key, database
# password, web-route password with its hash, and the worker's broker credential with its sha256; at each start, the
# sdlc-harness-dev profile's AWS credentials, copied fresh, for the signer only. The gateway's config is rendered from
# the register (D-94), with the squads of the platform checkout at SDLC_PLATFORM_DIR (none without it: the broker then
# refuses every key); once the gateway is up, its MCP servers and teams are provisioned and the broker's scoped admin
# key minted, or kept while it has more than 7 days left (ADR-0015 decision 7). Prints no secret.
# Usage: SDLC_SECRETS_DIR=<folder> SDLC_AGENTCORE_GATEWAY_URL=<url> SDLC_BROKER_RUN_CEILING_USD=<usd>
#        [SDLC_PLATFORM_DIR=<platform checkout>] docker/up.sh [down]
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
  SDLC_AGENTCORE_GATEWAY_URL="${SDLC_AGENTCORE_GATEWAY_URL:-unused}" \
    SDLC_BROKER_RUN_CEILING_USD="${SDLC_BROKER_RUN_CEILING_USD:-unused}" docker compose down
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
secret broker-credential # the worker's credential for the key broker; the broker gets only its sha256
digest="$(tr -d '\n' < "$SDLC_SECRETS_DIR/broker-credential" | openssl dgst -sha256 -r | cut -d' ' -f1)"
[[ "$digest" =~ ^[0-9a-f]{64}$ ]] || { echo "could not hash the broker credential" >&2; exit 1; }
printf '%s\n' "$digest" > "$SDLC_SECRETS_DIR/broker-credential.hash.new"
mv -f "$SDLC_SECRETS_DIR/broker-credential.hash.new" "$SDLC_SECRETS_DIR/broker-credential.hash"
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
# the broker holds the teams it read at its start: stopped first, so a failed step below leaves none minting from
# the old ones (security review 2027-01-01)
docker compose stop key-broker
render=(uv run --project "$repo" python -m sdlc_worker.gateway_config --root "$repo" --out "$PWD/gateway/rendered" --mcp)
[[ -n "${SDLC_PLATFORM_DIR:-}" ]] && render+=(--platform "$SDLC_PLATFORM_DIR")
"${render[@]}" # before the gateway starts: it reads the rendered config
docker compose up -d --wait --force-recreate otel-collector egress-proxy gateway-db agentcore-signer gateway
# the servers, the teams and the broker's scoped key, with the master key in this one call's environment only
SDLC_GATEWAY_ADMIN_KEY="$(cat "$SDLC_SECRETS_DIR/gateway-master-key")" "${render[@]}" \
  --admin-url http://127.0.0.1:4000 --broker-key "$SDLC_SECRETS_DIR/broker-key"
docker compose up -d --wait --force-recreate key-broker # after the key: it reads the key at start
echo "gateway up on http://127.0.0.1:4000 (admin key in \$SDLC_SECRETS_DIR/gateway-master-key); key broker on the keys"
echo "network; egress proxy: sdlc-egress-proxy"
