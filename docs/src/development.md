# Development and deployment

## Repository

| Path | Contents |
| --- | --- |
| `src/clientSide/gcode/` | SVG parsing, G-code generation, GRBL protocol, `microplotter-gcode` |
| `src/clientSide/machine/` | Controller interface, GRBL and Duet controllers, simulator, worker service, GPIO |
| `src/clientSide/camera.py` | Camera discovery and capture |
| `src/clientSide/web/` | Flask application: `api.py` (endpoints), `design.py` (design state), `settings_form.py` (Export tab fields), `templates/`, `static/` |
| `src/clientSide/ui/`, `app.py`, `workers.py` | Qt desktop application |
| `tests/` | Test suite |
| `profiles/` | Machine profiles |
| `examples/` | Sample designs |
| `deploy/` | Pi setup script, systemd unit, udev rule, deployment hook and scripts |
| `docs/` | This documentation (mdBook) |
| `scripts/githooks/` | Git hooks |

The web interface has no build step. Bootstrap 5 and Bootstrap Icons are
served from the `bootstrap-flask` package; the page's own code is plain
JavaScript modules in `src/clientSide/web/static/js/`:

| Module | Responsibility |
| --- | --- |
| `main.js` | Menus, keyboard shortcuts, file opening, state polling |
| `preview.js` | Toolpath preview canvas |
| `export-panel.js` | Export tab |
| `machine-panel.js` | Machine tab |
| `camera-dock.js` | Camera dock |
| `layout.js` | Splitters and dock visibility |
| `ui.js` | API requests, status bar and log, dialogs, stored preferences |

## Make targets

`make help` lists the targets. Targets that use the Pi connect over SSH as
`$(PI_USER)@$(PI)`, by default `plotter@microplotter.local`; another address
is given with `PI=`, for example `make deploy PI=10.42.0.1`.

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

The documentation is an mdBook in `docs/`. `.github/workflows/docs.yml` builds
it with mdBook 0.5.3 and publishes it to GitHub Pages
(https://minnesota-nanofabrication-club.github.io/microplotter/) on every
push to `main` that changes `docs/`. The repository's Pages source must be set
to *GitHub Actions* (Settings › Pages).

## Desktop application

The Qt application in `src/clientSide/ui/` provides the same functions for a
computer connected directly to the GRBL board:

```sh
uv run --extra desktop microplotter
```
