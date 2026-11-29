#!/usr/bin/env bash
# One-time setup, run ON THE PI (Raspberry Pi OS Lite 64-bit, Bookworm or Trixie).
# From the laptop:  make pi-setup        (copies this folder over and runs it)
#
#   bash pi-setup.sh [--no-eth-share] [--gpio] [--uart]
#
#   --no-eth-share  don't run a DHCP server on eth0 (use this if the Pi's
#                   Ethernet goes to a building network instead of your laptop)
#   --gpio          install the GPIO extra (stop button / status LED)
#   --uart          enable the GPIO 14/15 UART as /dev/serial0 for a GRBL board
#                   wired to the header instead of USB (needs a 5 V↔3.3 V level shifter)
#
# Safe to run again; every step is idempotent.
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

[ "$(id -u)" -ne 0 ] || { echo "run as your normal user (it uses sudo where needed), not root" >&2; exit 1; }

say "packages"
sudo apt-get update -q
PKGS=(git curl ca-certificates avahi-daemon dnsmasq-base)
command -v rpicam-vid >/dev/null || PKGS+=(rpicam-apps-lite)
[ "$GPIO" = 1 ] && PKGS+=(swig liblgpio-dev)
sudo apt-get install -y -q "${PKGS[@]}"

say "uv (Python toolchain; installs Python 3.14 per project, independent of the OS python)"
if ! command -v "$HOME/.local/bin/uv" >/dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
"$HOME/.local/bin/uv" --version

say "groups: serial (dialout), camera (video), gpio"
for g in dialout video gpio; do
  getent group "$g" >/dev/null && sudo usermod -aG "$g" "$ME"
done

say "udev: stable /dev/grbl symlink for the Arduino"
sudo install -m 644 "$HERE/99-microplotter.rules" /etc/udev/rules.d/99-microplotter.rules
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=tty || true

say "app directories and push-to-deploy git repo"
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

say "systemd service (port 80)"
sed -e "s|@USER@|$ME|g" -e "s|@HOME@|$HOME|g" "$HERE/microplotter.service" \
  | sudo tee /etc/systemd/system/microplotter.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable microplotter >/dev/null
# Let deploys restart the service without a password prompt.
SUDOERS=$(mktemp)
cat > "$SUDOERS" <<EOF
$ME ALL=(root) NOPASSWD: /usr/bin/systemctl restart microplotter, /usr/bin/systemctl start microplotter, /usr/bin/systemctl stop microplotter
EOF
sudo visudo -cf "$SUDOERS" >/dev/null && sudo install -m 440 "$SUDOERS" /etc/sudoers.d/microplotter
rm -f "$SUDOERS"

if [ "$ETH_SHARE" = 1 ]; then
  say "Ethernet: Pi = 10.42.0.1, laptop gets an address by DHCP (no gateway pushed)"
  sudo install -d /etc/NetworkManager/dnsmasq-shared.d
  sudo install -m 644 "$HERE/dnsmasq-shared.conf" /etc/NetworkManager/dnsmasq-shared.d/microplotter.conf
  if ! nmcli -t -f NAME con show | grep -qx microplotter-eth; then
    sudo nmcli con add type ethernet ifname eth0 con-name microplotter-eth \
      ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method link-local \
      connection.autoconnect yes connection.autoconnect-priority 100 >/dev/null
  fi
  # Applies the next time the cable is (re)plugged or on reboot, so we don't
  # cut off an SSH session that is running over eth0 right now.
fi

if [ "$UART" = 1 ]; then
  say "UART on GPIO 14/15 → /dev/serial0 (serial console off)"
  sudo raspi-config nonint do_serial_cons 1
  sudo raspi-config nonint do_serial_hw 0
fi

say "camera"
if rpicam-hello --list-cameras 2>&1 | grep -q "Available cameras"; then
  rpicam-hello --list-cameras 2>&1 | sed -n '1,6p'
else
  echo "No camera detected. Check the ribbon (contacts toward the HDMI ports on a Pi 4),"
  echo "and for non-Raspberry-Pi cameras add the right dtoverlay to /boot/firmware/config.txt."
fi

say "done"
cat <<EOF
Next, on your laptop:
  make deploy          # tests locally, pushes to the Pi, Pi tests + goes live
Then open  http://$(hostname).local  (Wi-Fi or Ethernet)  or  http://10.42.0.1  (Ethernet cable).
A reboot is needed once for the new groups$( [ "$UART" = 1 ] && echo ", UART" )$( [ "$ETH_SHARE" = 1 ] && echo " and Ethernet sharing" ): sudo reboot
EOF
