# Implementation status

Items that are not implemented yet, or are implemented but not verified on
the hardware. Everything not listed here is implemented and covered by the
test suite (`make test`), which runs against the GRBL and piezo simulators.

## Motion: API and GRBL layer

- [ ] Run the GRBL backend on the real Arduino: connect, status, streaming a
      job, jog and jog cancel, Move to, set zero, pause/resume, stop, alarms
      (so far tested only against `machine/sim.py`)
- [ ] Reconnect automatically when the USB serial port disappears and returns
- [ ] Check jogs and Move to against the stage size before sending them
      (GRBL soft limits are the only limit today)
- [ ] Show GRBL's planner and buffer state (`Bf:` in status reports) and the
      feed rate (`FS:`)
- [ ] Feed-rate and spindle overrides (GRBL real-time commands 0x90–0x9D)
- [ ] Start a job from a chosen line, and resume after a stop
- [ ] Dry run in GRBL check mode (`$C`)
- [ ] View and edit GRBL settings (`$$`, `$n=…`) in a form instead of the console
- [ ] Z probing / touch-off (`G38.2`)
- [ ] One controlling browser at a time (any connected browser can send commands)

## Motion: Duet 3

- [ ] Run `DuetController` against a Duet 3 (written from the documentation only)
- [ ] Keep the HTTP session alive during long jobs, and reconnect after `M999`
- [ ] Exact job progress (currently estimated from the file position)
- [ ] `config.g` for the microplotter: CNC mode (`M453`), steps/mm, limits, homing macros
- [ ] Network path between the Pi and the Duet (USB Ethernet adapter or shared network)

## Piezo board

- [ ] Run the web service with Andrew's firmware on the real Pico (start-up
      banner, replies and `status` polling over USB)
- [ ] Wire the GRBL dispenser output to J5 through a 5 V → 3.3 V level shifter
      and measure the switching latency in external mode
- [ ] Store the piezo frequency, amplitude and mode with a program or profile,
      and apply them before a job
- [ ] Calibrate amplitude percent against measured piezo voltage (Vpp)
- [ ] Host heartbeat so the output stops if the Pi stops talking (the firmware has none)
- [ ] Host-side piezo fixes, arming the piezo around a job, and hardware tests:
      see docs/src/piezo-integration-plan.md (phases 1–3)

## Camera

- [ ] Test the Raspberry Pi camera (`rpicam-vid`) and a USB camera on the Pi
- [ ] Camera calibration (pixels to mm, camera-to-nozzle offset); the alignment
      start offset assumes the tip itself is put on the marker
- [ ] Overlay the toolpath on the camera image; click on the image to move there

## SVG conversion and programs

- [ ] Fill or hatch closed shapes (only outlines are converted)
- [ ] Per-group settings (feed, piezo commands, dwell per layer or colour)
- [ ] Text in SVGs (must be converted to paths before opening)

## Web interface and files

- [ ] Access control: user accounts or a password; researcher folders are
      open to anyone who can reach the Pi
- [ ] HTTPS (needed for a browser to use the laptop's own camera)
- [ ] Renaming, moving and backups of researcher files (project sub-folders are done)
- [ ] Layout for phones and small tablets

## Desktop application

- [ ] Bring the Qt app up to date: G-code editor and preview, Z control,
      piezo board, files, G-code dialect and SVG unit settings
      (it has SVG conversion and GRBL control only)

## Deployment and infrastructure

- [ ] First `make deploy` of this version to the Pi (vpype's ARM64 wheels are
      confirmed only by dependency resolution)
- [ ] Fixed address for the Pi on UofM-IoT (DHCP reservation through CSE-IT)
- [ ] GitHub Pages: set the repository's Pages source to GitHub Actions
- [ ] Run the tests on GitHub Actions for pull requests
- [ ] Wiring diagrams in the documentation (Pi, Arduino, piezo board, camera)
