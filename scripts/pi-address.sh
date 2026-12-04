#!/usr/bin/env bash
# Prints the first of the given addresses where the Pi accepts SSH connections.
# Used by the Makefile to choose between microplotter.local (Ethernet, local
# Wi-Fi) and the campus-network address.
#
#   PI_MAC="aa:bb:cc:dd:ee:ff ..." scripts/pi-address.sh ADDRESS...
#
# If none answers and PI_MAC is set, the Pi is looked for on the local network
# by its MAC address (scripts/pi-arp.sh). If that fails too, the first address
# is printed so the command that uses it reports the connection error.
for address in "$@"; do
  if timeout 2 bash -c "exec 3<>/dev/tcp/$address/22" 2>/dev/null; then
    echo "$address"
    exit 0
  fi
done

if [ -n "${PI_MAC:-}" ]; then
  echo "pi-address: no answer from $*; searching the local network for $PI_MAC" >&2
  # shellcheck disable=SC2086  # one argument per MAC
  "$(dirname "$0")/pi-arp.sh" $PI_MAC && exit 0
fi
echo "$1"
