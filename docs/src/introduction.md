# Microplotter software

Control software for the nanofabClub microplotter, a GRBL/Duet-driven XY stage
that deposits material through a piezo-actuated micropipette.

It runs as a **web app on a Raspberry Pi 4** that sits at the machine. You use
it from any browser: no software to install on the laptop.

- **Ethernet cable** (laptop ↔ Pi): open <http://10.42.0.1> or <http://microplotter.local>
- **Wi-Fi** (same network as the Pi): open <http://microplotter.local>

## What it does

- Loads an **SVG design**, places it on the bed and turns it into **G-code**
  (physical size or fit-to-bed, layer/colour selection, path ordering)
- Shows a **toolpath preview** with the live head position
- **Connects to the motion board** (GRBL 1.1 over USB today, Duet 3 later),
  jogs, homes, sets work zero and streams jobs with pause/resume/stop
- Streams the **Pi camera** with an alignment crosshair and snapshots

## Pages

- [Raspberry Pi: web UI, camera, deployment](./raspberry-pi.md): choosing and
  flashing the OS, networking, the camera, and the test → deploy workflow
- [SVG → G-code export](./gcode-export.md): how designs become G-code, every
  setting, and the command-line tool
- [GRBL → Duet 3 migration notes](./grbl-to-duet.md): what changes when the
  Arduino/GRBL board is replaced by a Duet 3

## Quick start for developers

```sh
make dev       # web UI on http://localhost:8000 with a simulated GRBL board (port "sim") and test camera
make test      # test suite
make deploy    # test locally → push to the Pi → Pi re-tests → live, with automatic rollback
```

Source: <https://github.com/Minnesota-Nanofabrication-Club/microplotter>
