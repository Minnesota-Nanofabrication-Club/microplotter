#!/usr/bin/env bash
# Prepares a Raspberry Pi (Raspberry Pi OS Lite 64-bit, Bookworm or Trixie) to run
# the microplotter web service. `make pi-setup` copies deploy/ to the Pi and runs it.
#
#   pi-setup.sh [--no-eth-share] [--gpio] [--uart]
#
#   --no-eth-share  do not run a DHCP server on eth0; use when eth0 is connected to a
#                   network that already has one
#   --gpio          install the GPIO support (stop button, status LED)
#   --uart          enable the UART on GPIO 14/15 as /dev/serial0, for a GRBL board wired
#                   to the header; the Arduino's 5 V TX needs a level shifter to 3.3 V
#
# Every step can be repeated safely.
set -euo pipefail

ETH_SHARE=1 GPIO=0 UART=0
for arg in "$@"; do
  case $arg in
    --no-eth-share) ETH_SHARE=0 ;;
    --gpio) GPIO=1 ;;
    --uart) UART=1 ;;
    *) echo "unknown option $arg" >&2; exit 2 ;;
  esac
done

HERE=$(cd "$(dirname "$0")" && pwd)
ME=$(id -un)
APP="$HOME/microplotter"
REPO="$HOME/microplotter.git"
say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

[ "$(id -u)" -ne 0 ] || { echo "Run as the regular user; the script uses sudo where needed." >&2; exit 1; }

say "Packages"
sudo apt-get update -q
PKGS=(git curl ca-certificates avahi-daemon dnsmasq-base ffmpeg)
command -v rpicam-vid >/dev/null || PKGS+=(rpicam-apps-lite)
[ "$GPIO" = 1 ] && PKGS+=(swig liblgpio-dev)
sudo apt-get install -y -q "${PKGS[@]}"

say "uv (installs the Python version and packages each release needs)"
if ! command -v "$HOME/.local/bin/uv" >/dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
"$HOME/.local/bin/uv" --version

say "Groups: dialout (serial ports), video (cameras), gpio"
for g in dialout video gpio; do
  getent group "$g" >/dev/null && sudo usermod -aG "$g" "$ME"
done

say "udev rule: /dev/grbl for the Arduino"
sudo install -m 644 "$HERE/99-microplotter.rules" /etc/udev/rules.d/99-microplotter.rules
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=tty || true

say "Release directory and deployment repository"
mkdir -p "$APP/releases" "$HOME/.local/share/microplotter"
if [ ! -d "$REPO" ]; then
  git init -q --bare -b main "$REPO"
fi
install -m 755 "$HERE/post-receive" "$REPO/hooks/post-receive"
if [ "$GPIO" = 1 ]; then
  echo 'EXTRAS="--extra pi"' > "$APP/deploy.env"
else
  [ -f "$APP/deploy.env" ] || : > "$APP/deploy.env"
fi

say "systemd service on port 80"
sed -e "s|@USER@|$ME|g" -e "s|@HOME@|$HOME|g" "$HERE/microplotter.service" \
  | sudo tee /etc/systemd/system/microplotter.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable microplotter >/dev/null
# Deployments restart the service without a password prompt.
SUDOERS=$(mktemp)
cat > "$SUDOERS" <<EOF
$ME ALL=(root) NOPASSWD: /usr/bin/systemctl restart microplotter, /usr/bin/systemctl start microplotter, /usr/bin/systemctl stop microplotter
EOF
sudo visudo -cf "$SUDOERS" >/dev/null && sudo install -m 440 "$SUDOERS" /etc/sudoers.d/microplotter
rm -f "$SUDOERS"

if [ "$ETH_SHARE" = 1 ]; then
  say "Ethernet: 10.42.0.1, with DHCP for the connected computer"
  sudo install -d /etc/NetworkManager/dnsmasq-shared.d
  sudo install -m 644 "$HERE/dnsmasq-shared.conf" /etc/NetworkManager/dnsmasq-shared.d/microplotter.conf
  if ! nmcli -t -f NAME con show | grep -qx microplotter-eth; then
    sudo nmcli con add type ethernet ifname eth0 con-name microplotter-eth \
      ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method link-local \
      connection.autoconnect yes connection.autoconnect-priority 100 >/dev/null
  fi
  # The profile takes effect when the cable is next connected or after a reboot, so an
  # SSH session running over eth0 is not interrupted.
fi

if [ "$UART" = 1 ]; then
  say "UART on GPIO 14/15 as /dev/serial0 (serial console disabled)"
  sudo raspi-config nonint do_serial_cons 1
  sudo raspi-config nonint do_serial_hw 0
fi

say "Camera"
if rpicam-hello --list-cameras 2>&1 | grep -q "Available cameras"; then
  rpicam-hello --list-cameras 2>&1 | sed -n '1,6p'
else
  echo "No Raspberry Pi camera detected. On a Pi 4 the ribbon's contacts face the HDMI ports;"
  echo "cameras from other vendors need their dtoverlay in /boot/firmware/config.txt."
fi

say "Done"
cat <<EOF
Reboot once to apply the group membership$( [ "$UART" = 1 ] && echo ", the UART" )$( [ "$ETH_SHARE" = 1 ] && echo " and the Ethernet profile" ): sudo reboot
Then deploy from the development computer with: make deploy
The interface is served at http://$(hostname).local and, over Ethernet, http://10.42.0.1
EOF
