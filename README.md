# microplotter

Control software for the nanofabClub microplotter: SVG to G-code conversion,
GRBL and Duet machine control, and a live camera for alignment. It runs on a
Raspberry Pi 4 at the machine and is used through a web browser at
`http://microplotter.local` or, over the Pi's Ethernet port, `http://10.42.0.1`.

Documentation: <https://minnesota-nanofabrication-club.github.io/microplotter/>
(source in `docs/`).

## Commands

| Command | Action |
| --- | --- |
| `make dev` | Run the web interface at http://localhost:8000 with a simulated machine (port `sim`) and a test-pattern camera |
| `make test` | Run the tests |
| `make docs` | Build and serve the documentation |
| `make pi-setup` | Configure a freshly flashed Raspberry Pi |
| `make deploy` | Test, then deploy the committed code to the Pi |
| `make help` | List every target |
| `uv run microplotter-gcode --help` | Command-line conversion and streaming |
| `uv run --extra desktop microplotter` | Qt desktop application |

## Layout

| Path | Contents |
| --- | --- |
| `src/clientSide/gcode/` | SVG parsing, G-code generation, GRBL protocol, command-line tool |
| `src/clientSide/machine/` | Motion controller interface, GRBL and Duet controllers, simulator |
| `src/clientSide/camera.py` | Camera capture |
| `src/clientSide/web/` | Flask web application |
| `src/clientSide/ui/` | Qt desktop application |
| `deploy/` | Raspberry Pi setup and deployment |
| `profiles/` | Machine profiles |
| `docs/` | Documentation (mdBook) |
