# microplotter

Control software for the nanofabClub microplotter: G-code preview and editing,
SVG to G-code conversion, GRBL and Duet machine control, piezo drive control,
and a live camera for alignment. It runs on a
Raspberry Pi 4 at the machine and is used through a web browser at
`http://microplotter.local` or, over the Pi's Ethernet port, `http://10.42.0.1`.

Documentation: <https://minnesota-nanofabrication-club.github.io/microplotter/>
(source in `docs/`). What is not implemented or not yet verified on the
hardware is listed in [TODO.md](TODO.md).

## Commands

| Command | Action |
| --- | --- |
| `make dev` | Run the web interface at http://localhost:8000 with a simulated machine (port `sim`) and a test-pattern camera |
| `make test` | Run the tests |
| `make docs` | Build and serve the documentation |
| `make pi-setup` | Configure a freshly flashed Raspberry Pi |
| `make deploy` | Test, then deploy the committed code to the Pi |
| `make sync` | Copy the working tree to the Pi without committing (quick hardware tests) |
| `make pico-pi` | Install the piezo firmware on the Pico connected to the Pi |
| `make help` | List every target |
| `uv run microplotter-gcode --help` | Command-line conversion and streaming |
| `uv run --extra desktop microplotter` | Qt desktop application |

## Layout

| Path | Contents |
| --- | --- |
| `src/backend/` | Hardware backend: `Hardware` (motion + piezo + alignment) and its HTTP routes (`api.py`) |
| `src/backend/machine/` | Motion controller interface, GRBL protocol, GRBL and Duet controllers, simulator |
| `src/backend/piezo.py` | Piezo board (Pico) control |
| `src/backend/alignment.py` | Start offset from an alignment marker to the work zero |
| `src/clientSide/gcode/` | SVG to G-code (vpype), reading G-code, command-line tool |
| `src/clientSide/client.py` | Python client for the web API |
| `src/clientSide/camera.py` | Camera capture |
| `src/clientSide/web/` | Flask web application (page, design, files, camera) |
| `src/clientSide/ui/` | Qt desktop application |
| `firmware/pico-piezo/` | Pico firmware for the piezo board |
| `deploy/` | Raspberry Pi setup and deployment |
| `profiles/` | Machine profiles |
| `examples/` | Test designs: `calibration.svg`, `test-pattern.svg` |
| `docs/` | Documentation (mdBook) |
