# microplotter

Control software for the nanofabClub microplotter. It converts SVG designs to
G-code, drives the motion board (GRBL 1.1 now, Duet 3 later), and shows the
camera. It runs as a **web app on the Raspberry Pi**: open
http://microplotter.local (Wi-Fi) or http://10.42.0.1 (Ethernet cable) in any
browser.

Documentation: https://minnesota-nanofabrication-club.github.io/microplotter/
(source in `docs/`; preview with `mdbook serve docs --open`). Start with
`docs/src/raspberry-pi.md` for flashing the Pi, setup and the deploy workflow.

## Run

```sh
make dev                            # web UI on :8000, GRBL simulator (port "sim") + test camera
make test                           # tests
make pi-setup                       # one-time, on a freshly flashed Pi
make deploy                         # test → push → Pi re-tests → live (auto-rollback)
make sync                           # push the working tree straight to the Pi (quick iteration)

uv run microplotter-web --port 8000 --camera v4l2   # with the laptop webcam
uv run microplotter-gcode export design.svg --profile profiles/microplotter.toml
uv run microplotter-gcode ports
uv run --extra desktop microplotter # legacy Qt desktop app
```

## Layout

| Path | Purpose |
| --- | --- |
| `src/clientSide/__init__.py` | `main()` for the Qt app (imported lazily, so the Pi needs no PySide6) |
| `src/clientSide/web/server.py` | FastAPI app: REST actions, WebSocket live state, MJPEG camera, design/job state |
| `src/clientSide/web/static/` | the browser UI (plain HTML/CSS/JS, no build step) |
| `src/clientSide/camera.py` | camera → MJPEG via `rpicam-vid` (Pi), ffmpeg (webcam / test pattern) |
| `src/clientSide/machine/base.py` | `Controller` interface + normalised `MachineState` (board-independent) |
| `src/clientSide/machine/grbl.py` | GRBL backend (USB serial or Pi UART) |
| `src/clientSide/machine/duet.py` | Duet 3 / RepRapFirmware HTTP backend (untested on hardware) |
| `src/clientSide/machine/sim.py` | simulated GRBL board for development and tests |
| `src/clientSide/machine/service.py` | worker thread owning the connection; broadcasts events |
| `src/clientSide/machine/gpio.py` | optional Pi GPIO stop button / status LED |
| `deploy/` | Pi setup script, systemd unit, push-to-deploy hook, release activation/rollback |
| `Makefile` | laptop-side dev / deploy commands |
| `src/clientSide/app.py` | `QApplication` setup, stylesheet, `run()` |
| `src/clientSide/config.py` | app identity constants, `QSettings` accessor |
| `src/clientSide/gcode/svg.py` | SVG → polylines in mm (units, transforms, curves, layers, colours) |
| `src/clientSide/gcode/generate.py` | `PlotSettings`, placement, path ordering, G-code emission |
| `src/clientSide/gcode/grbl.py` | GRBL serial client: character-counting streaming, status, real-time commands |
| `src/clientSide/gcode/cli.py` | `microplotter-gcode` command line |
| `src/clientSide/ui/main_window.py` | `QMainWindow`: menus, toolbar, status bar, log dock, geometry persistence |
| `src/clientSide/ui/central.py` | preview + Export/Machine tabs; builds the job from the loaded SVG |
| `src/clientSide/ui/preview.py` | toolpath preview in machine coordinates |
| `src/clientSide/ui/export_panel.py` | `PlotSettings` form and layer/colour selection |
| `src/clientSide/ui/machine_panel.py` | connect, home, jog, console, run/pause/resume/stop |
| `src/clientSide/ui/jog_pad.py` | arrow pad for moving the head: 8 directions, jog cancel, step presets, shortcut keys |
| `src/clientSide/ui/camera_panel.py` | Camera dock: live view from a plugged-in camera or a network stream URL, crosshair, snapshots |
| `src/clientSide/ui/help_dialog.py` | Help › User guide (F1) |
| `src/clientSide/workers.py` | `MachineWorker`: GRBL connection on a `QThread` |
| `src/clientSide/resources/style.qss` | application stylesheet |
| `profiles/microplotter.toml` | machine profile (piezo commands, feeds, bed size) |
| `examples/calibration.svg` | two-layer test pattern |
