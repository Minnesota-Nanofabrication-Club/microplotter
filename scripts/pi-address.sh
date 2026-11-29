#!/usr/bin/env bash
# Prints the first of the given addresses where the Pi accepts SSH connections,
# or the first address if none answers. Used by the Makefile to choose between
# microplotter.local (Ethernet, local Wi-Fi) and the campus-network address.
#
#   scripts/pi-address.sh ADDRESS...
for address in "$@"; do
  if timeout 2 bash -c "exec 3<>/dev/tcp/$address/22" 2>/dev/null; then
    echo "$address"
    exit 0
  fi
done
echo "$1"
