# Development and deployment

## Repository

| Path | Contents |
| --- | --- |
| `src/backend/` | Hardware backend: `hardware.py` (`Hardware`: motion + piezo + alignment, coordinated stop), `api.py` (hardware HTTP routes), `alignment.py` (start offset from a marker) |
| `src/backend/machine/` | Controller interface, `grbl_protocol.py` (GRBL serial protocol), GRBL and Duet controllers, simulator, worker service, GPIO |
| `src/backend/piezo.py` | Piezo board protocol client, simulator and service |
| `src/clientSide/gcode/` | `settings.py` (PlotSettings), `convert.py` (SVG to G-code with vpype), `program.py` (reading G-code), `cli.py` (`microplotter-gcode`) |
| `src/clientSide/camera.py` | Camera discovery and capture |
| `src/clientSide/client.py` | Python client for the web API |
| `src/clientSide/web/` | Flask application: `api.py` (design, file and camera endpoints), `design.py` (SVG, program and settings), `files.py` (researcher folders), `settings_form.py` (Export tab fields), `templates/`, `static/` |
| `src/clientSide/ui/`, `app.py`, `workers.py` | Qt desktop application |
| `tests/` | Test suite |
| `firmware/pico-piezo/` | MicroPython firmware for the piezo board's Pico: `config.py`, `piezo_driver.py`, `main.py` |
| `profiles/` | Machine profiles |
| `examples/` | Sample designs |
| `deploy/` | Pi setup script, systemd unit, udev rule, deployment hook and scripts |
| `docs/` | This documentation (mdBook) |
| `scripts/githooks/` | Git hooks |
| `scripts/vendor-monaco.sh` | Copies the Monaco editor core into `static/vendor/monaco` |
| `scripts/pi-address.sh` | Chooses the Pi's address for the `make` targets |
| `scripts/pi-arp.sh` | Finds the Pi on the local network by its MAC address, when both addresses fail |
| `scripts/gen_api_docs.py` | Generates the code reference pages (Python through Sphinx, `docs/sphinx/conf.py`) and checks that code is documented |

The web interface has no build step. Bootstrap 5 and Bootstrap Icons are
served from the `bootstrap-flask` package, and the core of the Monaco editor
0.52.2 is kept in `static/vendor/monaco` (copied by `scripts/vendor-monaco.sh`;
later releases load every language service at start-up). The page's own code
is plain JavaScript modules in `src/clientSide/web/static/js/`:

| Module | Responsibility |
| --- | --- |
| `main.js` | Menus, keyboard shortcuts, file opening, state polling |
| `preview.js` | G-code preview (`Preview`) and SVG preview (`SvgPreview`) canvases |
| `gcode-editor.js` | G-code tab: Monaco editor and G-code syntax |
| `export-panel.js` | Export tab |
| `machine-panel.js` | Machine tab |
| `piezo-panel.js` | Piezo tab |
| `files-panel.js` | Files tab |
| `camera-dock.js` | Camera dock |
| `layout.js` | Splitters and dock visibility |
| `ui.js` | API requests, status bar and log, dialogs, stored preferences |

## Make targets

`make help` lists the targets. Targets that use the Pi connect over SSH as
`$(PI_USER)@$(PI)` (user `plotter`). Unless `PI` is given, the address is the
first of `microplotter.local` (Ethernet, local Wi-Fi) and `PI_FALLBACK`
(default `10.133.217.21`, the Pi's address on the campus network) that accepts
SSH connections, as chosen by `scripts/pi-address.sh`. If neither answers and
`PI_MAC` (the Pi's Ethernet and/or Wi-Fi MAC, set in the Makefile) is given,
`scripts/pi-arp.sh` looks for that MAC on the local network: first in the
neighbour table, then with `arp-scan` if installed (`sudo dnf install
arp-scan`; asks for the sudo password), otherwise with a ping sweep of
networks up to /20. ARP only reaches the network segment the laptop is on, so
this finds the Pi on Ethernet, a hotspot or home Wi-Fi when mDNS fails, but
not across campus subnets. The check runs once per `make` invocation and only
for targets that use the Pi; `make deploy PI=10.42.0.1` skips it.

| Target | Action |
| --- | --- |
| `help` | List the targets (the default) |
| `dev` | Run the web interface at http://localhost:8000 (`PORT=` to change) with the test-pattern camera, the simulator available as port `sim`, data in `.dev-data/`, and reloading on code changes |
| `test` | Run the test suite |
| `docs` | Build this documentation and serve it at http://localhost:3000 |
| `hooks` | Use the repository's git hooks, which run the tests before a push to the Pi |
| `pi-remote` | Point the git remote `pi` at the Pi |
| `pi-setup` | Run `deploy/pi-setup.sh` on a freshly flashed Pi; `SETUP_ARGS` passes options (see [Raspberry Pi](./raspberry-pi.md#setup-script)) |
| `deploy` | Run the tests, then push the committed `HEAD` to the Pi, which tests it again and makes it live |
| `sync` | Copy the working tree, including uncommitted changes, to the Pi and make it live without running tests (`SKIP_TESTS=0` runs them) |
| `rollback` | Make the previous release live again |
| `status` | Show the service status, the live release and its version |
| `logs` | Follow the service log |
| `ssh` | Open a shell on the Pi |
| `open` | Open the Pi's web interface in the browser |
| `pico` | Copy the piezo firmware to a Pico connected to this computer with mpremote and restart it (`PICO_PORT=` selects the port) |
| `pico-pi` | The same for the Pico connected to the Pi (`/dev/piezo`); the Piezo tab must be disconnected first |
| `pico-console` | Open the firmware's command console on a Pico connected to this computer |

## Deployment

`make deploy` pushes `HEAD` to the `main` branch of `~/microplotter.git` on
the Pi. The repository's `post-receive` hook unpacks the commit into
`~/microplotter/releases/<date>-<sha>/`, writes the revision to `REVISION`,
and runs that release's `deploy/activate-release.sh`:

1. `uv sync` installs the locked dependencies into the release's `.venv`,
   downloading Python and packages only when they are not already cached.
2. The test suite runs on the Pi. If it fails, the live release is not changed.
3. `~/microplotter/current` is pointed at the release and the service is
   restarted.
4. The script waits up to 30 seconds for `/api/health` to report the release's
   revision. Otherwise it points `current` back at the previous release,
   restarts the service and exits with an error.

The five newest releases are kept. `make rollback` activates the newest
release other than the live one, without running tests. `make sync` copies the
working tree to `releases/dev/` and activates it the same way; the files
excluded from the copy are listed in `deploy/sync-exclude`.

Only committed changes are deployed by `make deploy`. Files marked
`export-ignore` in `.gitattributes` (documentation and hardware files) are not
copied to the Pi.

## Tests

`make test` runs the suite with pytest. The web and machine tests use the
simulator, so no hardware is needed; they run on the development computer and
on the Pi during every deployment.

## Documentation site

The documentation is an mdBook in `docs/`. The *Code reference* pages
(`docs/src/reference/`) are generated from the docstrings and JSDoc comments
by `scripts/gen_api_docs.py`, which runs Sphinx autodoc with the Markdown
builder for the Python pages. Sphinx imports the code from the project's
virtual environment and is in the `docs` dependency group, which is not
installed on the Pi. Run `make api-docs` after changing docstrings and
commit the result. `tests/test_docs.py` fails when code is undocumented or the
pages are out of date (on the Pi, where `docs/` is not deployed, only the
docstring check runs). The comment style is described in
[Contributing](./contributing.md). `.github/workflows/docs.yml` builds
it with mdBook 0.5.3 and publishes it to GitHub Pages
(https://minnesota-nanofabrication-club.github.io/microplotter/) on every
push to `main` that changes `docs/`. The repository's Pages source must be set
to *GitHub Actions* (Settings › Pages).

## Desktop application

The Qt application in `src/clientSide/ui/` provides SVG export and GRBL
control for a computer connected directly to the GRBL board; G-code editing,
Z positioning and the piezo board are available only in the web interface.

```sh
uv run --extra desktop microplotter
```
