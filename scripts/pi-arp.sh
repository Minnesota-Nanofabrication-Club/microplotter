#!/usr/bin/env bash
# Finds the Pi on the local network by its MAC address and prints its IPv4
# address. scripts/pi-address.sh runs it only when microplotter.local and the
# fallback address both fail (for example a new DHCP address on Ethernet or a
# hotspot, where mDNS is not working).
#
#   scripts/pi-arp.sh MAC...        # the Pi's Ethernet and/or Wi-Fi MAC (PI_MAC in the Makefile)
#
# Steps, stopping at the first address that accepts SSH:
#   1. the kernel's neighbour table (ip neigh): instant, no root;
#   2. arp-scan on each local network, if installed (asks for the sudo password);
#   3. otherwise a ping sweep of each local network (networks larger than /20
#      are not swept: too slow), then the neighbour table again.
#
# ARP only reaches the network segment this computer is on: a Pi behind a
# router, or on campus Wi-Fi that isolates clients, cannot be found this way.
# Messages go to stderr; only the address goes to stdout. Exit 1 if not found.

set -u
SWEEP_MAX_PREFIX=20   # smallest prefix (largest network) the ping sweep covers
SSH_TIMEOUT=2         # s

[ $# -gt 0 ] || { echo "pi-arp: no MAC address given (set PI_MAC in the Makefile)" >&2; exit 1; }
macs=$(printf '%s\n' "$@" | tr 'A-F' 'a-f')

say() { echo "pi-arp: $*" >&2; }

# Local IPv4 networks as "interface address/prefix", skipping VPNs and containers.
networks() {
  ip -4 -o addr show scope global | awk '{print $2, $4}' | grep -Ev '^(tailscale|docker|br-|veth|virbr|tun|wg)'
}

# Print the IPs in "IP MAC" lines on stdin whose MAC is one of ours.
match() {
  awk -v macs="$macs" 'BEGIN { n = split(macs, m, "\n"); for (i = 1; i <= n; i++) want[m[i]] = 1 }
                       want[tolower($2)] { print $1 }'
}

accepts_ssh() { timeout "$SSH_TIMEOUT" bash -c "exec 3<>/dev/tcp/$1/22" 2>/dev/null; }

# Print the first candidate that accepts SSH and exit.
try() {
  local ip
  for ip in $1; do
    if accepts_ssh "$ip"; then
      say "found the Pi at $ip by its MAC address"
      echo "$ip"
      exit 0
    fi
    say "$ip has the Pi's MAC but does not accept SSH"
  done
}

neighbours() { ip -4 neigh show | awk '{ for (i = 1; i < NF; i++) if ($i == "lladdr") print $1, $(i + 1) }'; }

# All host addresses of a network, for the ping sweep.
hosts() {
  python3 -c 'import ipaddress, sys; print("\n".join(map(str, ipaddress.ip_interface(sys.argv[1]).network.hosts())))' "$1"
}

try "$(neighbours | match)"

if command -v arp-scan >/dev/null; then
  while read -r iface cidr; do
    say "arp-scan on $iface ($cidr); sudo may ask for your password"
    try "$(sudo arp-scan --quiet --plain --interface "$iface" --localnet 2>/dev/null | match)"
  done < <(networks)
else
  say "arp-scan is not installed (sudo dnf install arp-scan); falling back to a ping sweep"
  while read -r iface cidr; do
    prefix=${cidr#*/}
    if [ "$prefix" -lt "$SWEEP_MAX_PREFIX" ]; then
      say "skipping $iface ($cidr): too large to ping-sweep, install arp-scan"
      continue
    fi
    say "ping sweep of $cidr on $iface"
    hosts "$cidr" | xargs -P 256 -I{} ping -c 1 -W 1 -I "$iface" {} >/dev/null 2>&1
    try "$(neighbours | match)"
  done < <(networks)
fi

say "the Pi's MAC address is not on the local network"
exit 1
