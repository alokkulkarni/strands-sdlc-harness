#!/bin/bash
# The build host's start (SDD §6.5, D-100, D-101).
# - `per-run` (M07's Linux stand-in, one container per run): its host keys, made now and read by the worker through
#   Docker, and sshd's privilege separation folder; no daemon listens: the worker reaches sshd through
#   `docker exec -i <host> /usr/sbin/sshd -i` and runs the helper as root through `docker exec`, so no admin key.
# - otherwise (a shared host): its host keys, made at its first start (a volume on /etc/ssh keeps them, so the key
#   pinned in governance/build-hosts.yaml holds); the admin's one public key, mounted read-only, as its only
#   authorized key, in root's folder, which the admin cannot change; then sshd in the foreground.
set -euo pipefail
if [ "${1:-}" = "per-run" ]; then
    ssh-keygen -A
    install -d -m 0755 /run/sshd
    exec sleep infinity
fi
admin="${SDLC_ADMIN_USER:?}"
mounted=/run/secrets/build-host-admin.pub
[ -s "$mounted" ] || { echo "no admin public key at $mounted" >&2; exit 1; }
ssh-keygen -A
head -n 1 "$mounted" > "/etc/ssh/authorized_keys/$admin"
chmod 0644 "/etc/ssh/authorized_keys/$admin"
install -d -m 0755 /run/sshd
exec /usr/sbin/sshd -D -e
