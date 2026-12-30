#!/bin/bash
# The build host's start (SDD §6.5, D-100): its host keys, made at its first start (a volume on /etc/ssh keeps them,
# so the key pinned in governance/build-hosts.yaml holds); the admin's one public key, mounted read-only, as its only
# authorized key, which the admin cannot change; then sshd in the foreground.
set -euo pipefail
admin="${SDLC_ADMIN_USER:?}"
mounted=/run/secrets/build-host-admin.pub
[ -s "$mounted" ] || { echo "no admin public key at $mounted" >&2; exit 1; }
ssh-keygen -A
install -d -m 0750 -o root -g "$admin" "/home/$admin/.ssh"
head -n 1 "$mounted" > "/home/$admin/.ssh/authorized_keys"
chown root:"$admin" "/home/$admin/.ssh/authorized_keys"
chmod 0640 "/home/$admin/.ssh/authorized_keys"
install -d -m 0755 /run/sshd
exec /usr/sbin/sshd -D -e
