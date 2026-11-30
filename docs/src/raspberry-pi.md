# Raspberry Pi
to ssh run
ssh plotter@10.133.217.21
to view server enter https://10.133.217.21 in the browser. You must be connected
to eduroam or the umntc vpn.

The web service runs on a Raspberry Pi 4 Model B with Raspberry Pi OS Lite
(64-bit). This page describes the operating system choice, preparing the SD
card, and what the setup script configures.

## Operating system

Raspberry Pi OS Lite (64-bit) is used because the Pi camera stack (libcamera
and `rpicam-apps`) is supported and configured out of the box, including
automatic camera detection, and because it manages networking with
NetworkManager, which the Ethernet configuration relies on. The Lite image has
no desktop environment. Bookworm and Trixie releases both work.

| Alternative | Reason not used |
| --- | --- |
| Raspberry Pi OS with desktop | The desktop is not needed and uses memory and CPU time. |
| Ubuntu Server | Pi camera support has to be built or installed separately. |
| DietPi | Camera and network configuration would have to be done manually. |
| DuetPi | Needed only when a Duet board is driven by the Pi over SPI; the Duet is planned as a standalone network board. |

The application does not use the operating system's Python: `uv` installs the
Python version from `.python-version` (3.14) and the dependencies for each
release, and the camera is driven through the `rpicam-vid` and `ffmpeg`
programs rather than Python bindings.

## Preparing the SD card

The card is written with Raspberry Pi Imager (`sudo dnf install rpi-imager` on
Fedora; also available as a Flatpak). Its OS customisation settings configure
the first boot:

| Setting | Value |
| --- | --- |
| Device | Raspberry Pi 4 |
| Operating system | Raspberry Pi OS (other) › Raspberry Pi OS Lite (64-bit) |
| Hostname | `microplotter` |
| Username | `plotter`, a shared machine account; the Makefile uses this name (`PI_USER`) |
| Password | Required; it is the `sudo` password |
| Wireless LAN | A network with internet access for installing packages (see [Networking](./networking.md)), and the country |
| Services | SSH with public-key authentication, using the developer's public key |

The camera ribbon cable is connected before powering on; on a Pi 4 its
contacts face the HDMI ports. The first boot takes a few minutes, after which
the Pi answers as `microplotter.local` on the configured Wi-Fi network.

## Setup script

`make pi-setup` copies `deploy/` to the Pi and runs `deploy/pi-setup.sh`,
which asks for the `sudo` password. Every step can be repeated safely.

| Step | Result |
| --- | --- |
| Packages | `git`, `curl`, `avahi-daemon`, `dnsmasq-base`, `ffmpeg`, and `rpicam-apps-lite` if missing |
| uv | Installed in `~/.local/bin` |
| Groups | The user joins `dialout` (serial ports), `video` (cameras) and `gpio` |
| udev rule | `/dev/grbl` points at the Arduino (`deploy/99-microplotter.rules`) |
| Deployment repository | Bare git repository `~/microplotter.git` with the `post-receive` hook; releases in `~/microplotter/releases/` |
| Service | `/etc/systemd/system/microplotter.service`, enabled, serving port 80 |
| sudoers | The user may restart the service without a password, so deployments can restart it |
| Ethernet | NetworkManager profile `microplotter-eth`: address 10.42.0.1 with DHCP for the connected computer (see [Networking](./networking.md)) |
| Camera check | Lists the detected Raspberry Pi cameras |

Options, passed with `make pi-setup SETUP_ARGS="…"`:

| Option | Effect |
| --- | --- |
| `--no-eth-share` | Skips the Ethernet profile, for a Pi whose Ethernet port is connected to a network with its own DHCP server |
| `--gpio` | Installs the GPIO support (`swig`, `liblgpio-dev`, and the `pi` extra in every release) |
| `--uart` | Enables the UART on GPIO 14/15 as `/dev/serial0` and disables the serial console |

A reboot applies the group membership, the UART setting and the Ethernet
profile. The first release is then installed with `make deploy`
(see [Development and deployment](./development.md)).

## Files on the Pi

| Path | Contents |
| --- | --- |
| `~/microplotter.git` | Deployment repository; pushes to `main` create releases |
| `~/microplotter/releases/<date>-<sha>/` | One directory per release, each with its own `.venv`; the five newest are kept |
| `~/microplotter/releases/dev/` | Working tree copied by `make sync` |
| `~/microplotter/current` | Symbolic link to the live release |
| `~/microplotter/deploy.env` | Options for every release, e.g. `EXTRAS="--extra pi"` |
| `~/.local/share/microplotter/` | Settings (`settings.json`) and the last design (`design.svg`, `design.json`); kept across releases |
| `/etc/systemd/system/microplotter.service` | The service; local changes go in `sudo systemctl edit microplotter` |

## Duet Setup

Duet is a board manufacture for 3d printer controllers. In this project we are
using the duet in sbc mode. The rpi 4 is the controller. In order to set up the
duet, the following commands must be run to set up the software.

sudo raspi-config

Then enable the spi interface

Run these commands.
wget -q https://pkg.duet3d.com/duet3d.gpg
wget -q https://pkg.duet3d.com/duet3d.list
sudo mv duet3d.gpg /etc/apt/trusted.gpg.d/
sudo mv duet3d.list /etc/apt/sources.list.d/duet3d.list
sudo chown root:root /etc/apt/trusted.gpg.d/duet3d.gpg
sudo chown root:root /etc/apt/sources.list.d/duet3d.list

sudo apt-get install apt-transport-https
sudo apt-get update
sudo apt-get install duetsoftwareframework

Then run this command to increase the spi size and reboot

echo "options spidev bufsiz=8192" | sudo tee /etc/modprobe.d/spidev.conf
sudo reboot

Update the duet web server config to use a different port than the main web ui.
Update the 127.0.0.1 with * to make it open to the outside world. We will just
be using the web ui which supports both duet and grbl so its just going to be
used as an api.

"Kestrel": {
  "Endpoints": {
    "Http": {
      "Url": "http://127.0.0.1:8080"
    }
  }
}

Then start the server

sudo systemctl start duetcontrolserver

check logs if failed.

sudo journalctl -u duetcontrolserver

Run this once set up to make it run on boot.

sudo systemctl enable duetwebserver
