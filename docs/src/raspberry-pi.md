# Raspberry Pi: web UI, camera and deployment

The Raspberry Pi 4 runs everything: the web UI, SVG → G-code, the camera
stream and the connection to the motion board. You use the plotter from any
browser — no software on the laptop.

```
 laptop ── Ethernet cable ──┐                         ┌── USB ── Arduino + GRBL (now)
 phone/laptop ── Wi-Fi ─────┤  Raspberry Pi 4         ├── CSI ribbon ── Pi camera
                            │  microplotter-web :80   └── Ethernet/LAN ── Duet 3 (later)
                            └─ http://microplotter.local  ·  http://10.42.0.1
```

## 1. Operating system: Raspberry Pi OS Lite (64-bit)

**Use Raspberry Pi OS Lite, 64-bit** (the current Debian-based release; Trixie
at the time of writing, Bookworm also works).

| Option | Verdict |
| --- | --- |
| **Raspberry Pi OS Lite 64-bit** | ✅ Official camera stack (libcamera / `rpicam-apps`) works out of the box, including `camera_auto_detect`; NetworkManager for the Ethernet link; headless, no desktop eating RAM/CPU. |
| Raspberry Pi OS with desktop | Works, but the desktop is wasted on a headless machine. |
| Ubuntu Server | Pi camera support lags behind (libcamera has to be built or PPA'd). |
| DietPi | Lean, but camera and networking setup is on you. |
| DuetPi | Only needed if the Duet is driven *by* the Pi over SPI (SBC mode). We plan to use the Duet 3 standalone over Ethernet, so not needed. |

The app doesn't depend on the OS Python: `uv` installs Python 3.14 for the
project, and the camera is driven through the `rpicam-vid` program rather than
Python bindings.

## 2. Flashing the SD card

Use **Raspberry Pi Imager** on the laptop (`sudo dnf install rpi-imager`, or
the Flathub package). Its OS customisation does all the first-boot setup.

1. *Device*: Raspberry Pi 4 → *OS*: Raspberry Pi OS (other) → **Raspberry Pi OS Lite (64-bit)** → *Storage*: the SD card.
2. *Edit settings* (OS customisation):
   - **Hostname:** `microplotter`
   - **Username / password:** `plotter` (a shared machine account, not a personal one; the Makefile expects this name, override with `PI_USER=`). Use a real password: it is the `sudo` password.
   - **Wireless LAN:** your Wi-Fi SSID/password and country
   - **Locale:** your time zone
   - **Services → Enable SSH → Allow public-key authentication only**, paste `~/.ssh/id_ed25519.pub`
3. Write, put the card in the Pi, connect the camera ribbon (Pi 4: contacts face the HDMI ports), power on.
4. After a minute: `ssh plotter@microplotter.local` should work over Wi-Fi.

## 3. One-time setup

From the repository on the laptop:

```sh
make pi-setup                      # PI=microplotter.local PI_USER=plotter by default
make pi-setup SETUP_ARGS="--gpio"  # also install GPIO support (stop button / LED)
```

This copies `deploy/` to the Pi and runs `deploy/pi-setup.sh` there, which:

- installs `git`, `rpicam-apps`, `dnsmasq-base` and **uv**
- adds you to the `dialout` (serial), `video` (camera) and `gpio` groups
- adds a udev rule so the Arduino is always **`/dev/grbl`**
- creates the push-to-deploy repo `~/microplotter.git` and the release folder `~/microplotter/`
- installs and enables the **`microplotter` systemd service** on port 80
- configures **Ethernet sharing** (below)
- checks that the camera is detected

Then `sudo reboot` once on the Pi, and do the first deploy: `make deploy`.

## 4. Connecting from the laptop

**Ethernet cable (direct):** the Pi's `eth0` is `10.42.0.1` and hands your
laptop an address by DHCP. It does *not* advertise itself as gateway or DNS,
so the laptop keeps its internet over Wi-Fi. Plug in and open
**http://10.42.0.1** or **http://microplotter.local**. Nothing to configure
on the laptop.

> ⚠️ Because the Pi runs a DHCP server on `eth0`, don't plug that port into a
> building/lab network. If you need to, re-run setup with `--no-eth-share`
> (and delete the profile: `sudo nmcli con delete microplotter-eth`).

**Wi-Fi:** any device on the same network opens **http://microplotter.local**.
Every browser sees and controls the same machine state.

## 5. Development workflow

```
 edit on laptop ──► make dev (simulator + test camera, auto-reload)
       │
       ├─► make sync     quick: copy working tree to the Pi, restart (no tests, uncommitted OK)
       │
       └─► git commit ─► make deploy
                           1. tests on the laptop          (fail → stop)
                           2. git push to the Pi
                           3. Pi: build release, run tests (fail → previous release stays live)
                           4. switch + restart, health check (fail → automatic rollback)
```

| Command | What it does |
| --- | --- |
| `make dev` | Web UI on http://localhost:8000 with the GRBL **simulator** (pick port `sim`) and an ffmpeg **test-pattern camera**. Restarts on code changes. |
| `make test` | Test suite. |
| `make deploy` | The "CI" path. Only committed code (`HEAD`) is deployed. |
| `make sync` | Fast hardware iteration: rsync the working tree to `releases/dev` and make it live. `SKIP_TESTS=0 make sync` to test there too. |
| `make rollback` | Make the previous release live again. |
| `make logs` / `make status` / `make ssh` / `make open` | Logs (`journalctl -f`), service status and live revision, shell, open the UI. |

Releases live in `~/microplotter/releases/<date>-<sha>/`, with
`~/microplotter/current` pointing at the live one; the last five are kept.
Settings and the last loaded design are in `~/.local/share/microplotter/`, so
they survive deploys. `git push pi` directly also works; the
`scripts/githooks/pre-push` hook runs the tests first (`make hooks` enables it).

You can still SSH in and edit `~/microplotter/current` by hand for a quick
experiment; `sudo systemctl restart microplotter` to apply. The next deploy
replaces it, so copy anything you want to keep back to the repo.

## 6. Camera

Served as MJPEG at `/camera/stream.mjpg` (snapshot: `/camera/snapshot.jpg`),
captured by `rpicam-vid`. The capture process only runs while someone is
watching. Configure it in the service (`sudo systemctl edit microplotter`):

```ini
[Service]
Environment=MICROPLOTTER_CAMERA_WIDTH=1640
Environment=MICROPLOTTER_CAMERA_HEIGHT=1232
Environment=MICROPLOTTER_CAMERA_FPS=15
Environment=MICROPLOTTER_CAMERA_ARGS=--hflip --vflip --lens-position 8
```

Test the camera on its own: `rpicam-hello --list-cameras`, `rpicam-still -o test.jpg`.

## 7. Talking to the motion board

All boards sit behind one interface (`clientSide.machine.Controller`): the
UI and job code never see GRBL strings or Duet JSON.

| Board | Link | Class | Status |
| --- | --- | --- | --- |
| Arduino + GRBL 1.1 | USB → `/dev/grbl` (or `/dev/ttyUSB0`, `/dev/ttyACM0`) | `GrblController` | ✅ streams with character counting |
| Arduino + GRBL via header | Pi UART GPIO14/15 → `/dev/serial0` (`pi-setup.sh --uart`) | `GrblController` | ✅ needs a **5 V ↔ 3.3 V level shifter** |
| Simulator | port `sim` | `GrblController` + `SimulatedGrbl` | ✅ for development |
| Duet 3 (RRF 3, standalone) | Ethernet, HTTP `rr_*` API | `DuetController` | ⚠️ written from the API docs, **untested on hardware** |

For the Duet: give it an address reachable from the Pi. The Pi's own Ethernet
port goes to the laptop, so either put both on the same Wi-Fi/LAN, or add a
USB-Ethernet adapter to the Pi for a dedicated Pi ↔ Duet link. Put `M453` (CNC
mode) in the Duet's `config.g` so `M3`/`M5` drive the piezo output, and a
`homeall.g` for `G28`. `M0` pauses between layers are rewritten to `M226` on
upload, because `M0` means *stop* on RRF.

### GPIO

`clientSide.machine.gpio` adds an optional stop button and status LED via
`gpiozero` (`make pi-setup SETUP_ARGS=--gpio`, then set
`MICROPLOTTER_ESTOP_PIN` / `MICROPLOTTER_LED_PIN` in the service). The button
is a convenience stop. A real E-stop must cut motor and piezo power in hardware.
