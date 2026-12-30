#!/usr/bin/env bash
# S-01's SSH half (D-34; M07's entry spike, D-89): the stock Strands SshSandbox against M07's build host container.
# Builds docker/build-host and the spike's client image, starts two hosts (ports 22 and 2222) and the client on a
# network of their own, runs spikes/tests/test_s01_ssh_sandbox.py in the client, and prints its findings. Everything
# it starts it removes; no key or known-hosts file is written outside its own temporary folder.
set -euo pipefail
cd "$(dirname "$0")/../.."
tag="sdlc-spike-$(date +%s)-$$"
work="$(mktemp -d)"
net="$tag-net" host="$tag-host" host2="$tag-host2222"
cleanup() {
  docker rm --force "$host" "$host2" >/dev/null 2>&1 || true
  docker network rm "$net" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
mkdir -p "$work/keys" "$work/secrets" "$work/out"
ssh-keygen -q -t ed25519 -N "" -f "$work/keys/admin"
ssh-keygen -q -t ed25519 -N "" -f "$work/keys/run"
cp "$work/keys/admin.pub" "$work/secrets/build-host-admin.pub"
chmod 0644 "$work/secrets/build-host-admin.pub" "$work/keys/"*
docker/build-host/build.sh sdlc-build-host:spike harness-admin --quiet >/dev/null
docker buildx build --load --quiet --tag sdlc-spike-ssh-client:spike --file spikes/m07/Dockerfile.client . >/dev/null
docker network create "$net" >/dev/null
docker run --detach --name "$host" --network "$net" --network-alias build-host \
  --volume "$work/secrets:/run/secrets:ro" sdlc-build-host:spike >/dev/null
docker run --detach --name "$host2" --network "$net" --network-alias build-host-2222 \
  --volume "$work/secrets:/run/secrets:ro" --entrypoint /bin/bash sdlc-build-host:spike \
  -c 'echo "Port 2222" > /etc/ssh/sshd_config.d/01-port.conf && exec /usr/local/sbin/sdlc-build-host' >/dev/null
key_of() {
  for _ in $(seq 1 50); do
    if docker exec "$1" test -s /etc/ssh/ssh_host_ed25519_key.pub && docker exec "$1" pgrep -x sshd >/dev/null; then
      docker exec "$1" cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub
      return
    fi
    sleep 0.2
  done
  echo "the host $1 did not start" >&2
  exit 1
}
k1="$(key_of "$host")" k2="$(key_of "$host2")"
status=0
docker run --rm --network "$net" \
  --volume "$PWD/spikes:/src:ro" --volume "$work/keys:/keys-in:ro" --volume "$work/out:/out" \
  --env SPIKE_SSH_HOST=build-host --env SPIKE_SSH_HOST_2222=build-host-2222 \
  --env SPIKE_HOST_KEY="$k1" --env SPIKE_HOST_KEY_2222="$k2" --env SPIKE_KEYS=/keys --env SPIKE_ADMIN=harness-admin \
  --workdir /src sdlc-spike-ssh-client:spike \
  bash -c 'mkdir -m 700 /keys && cp /keys-in/* /keys/ && chmod 600 /keys/admin /keys/run &&
    python -m pytest -q -p no:cacheprovider -c /src/pyproject.toml --rootdir /src tests/test_s01_ssh_sandbox.py' \
  || status=$?
echo "--- findings"
cat "$work/out/findings.txt" 2>/dev/null || true
exit "$status"
