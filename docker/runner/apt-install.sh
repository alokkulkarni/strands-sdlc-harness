#!/bin/bash
# apt-install.sh <snapshot> <package>...: installs the packages from the dated Ubuntu snapshot (carried from
# sdlc-harness 21adf8c's install-tools.sh). The snapshot is HTTPS, so CA certificates come first from the base's own
# archive; then every apt source points at the snapshot, apt refuses to go on unless each one does, and the packages
# (CA certificates again) are installed from it with the archive's signatures.
set -euo pipefail
snapshot="$1"
shift
sources=/etc/apt/sources.list.d/ubuntu.sources
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates >/dev/null
sed -E -i "s#^URIs: https?://[^ ]*(archive|security|ports)\.ubuntu\.com/ubuntu(-ports)?/?#URIs: https://snapshot.ubuntu.com/ubuntu/${snapshot}/#" "$sources"
grep -q '^URIs:' "$sources" || { echo "no URIs in $sources" >&2; exit 1; }
others="$(grep '^URIs:' "$sources" | grep -v "https://snapshot.ubuntu.com/ubuntu/${snapshot}/" || true)"
if [ -n "$others" ]; then
  echo "an apt source does not point at the snapshot ${snapshot}: ${others}" >&2
  exit 1
fi
apt-get update -qq
apt-get install -y -qq --no-install-recommends --allow-downgrades ca-certificates "$@" >/dev/null
rm -rf /var/lib/apt/lists/* /var/cache/apt/*
