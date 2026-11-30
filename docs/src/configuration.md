# Configuration

## Web service

`microplotter-web` (or `python -m clientSide.web`) starts the web service. On
the Pi it is started by the `microplotter` systemd service.

| Option | Environment variable | Default | Meaning |
| --- | --- | --- | --- |
| `--host` | `MICROPLOTTER_HOST` | `0.0.0.0` | Address to listen on |
| `--port` | `MICROPLOTTER_PORT` | `8000` (`80` in the service) | TCP port |
| `--camera` | `MICROPLOTTER_CAMERA` | `auto` | Initial camera source (see [Camera](./camera.md)) |
| `--data` | `MICROPLOTTER_DATA` | `~/.local/share/microplotter` | Directory for settings and the last design |
| | `MICROPLOTTER_PROFILES` | `profiles/` in the repository | Directory of machine profiles |
| | `MICROPLOTTER_FILES` | the service user's home directory | Root of the researcher folders (Files tab); on the Pi `/home/plotter` |
| `--debug` | | off | Flask's development server with automatic reloading, instead of waitress |

In production the application is served by waitress with 16 threads; each
open camera stream occupies one thread.

### Camera

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `MICROPLOTTER_CAMERA_WIDTH`, `_HEIGHT` | 1280, 720 | Capture resolution |
| `MICROPLOTTER_CAMERA_FPS` | 20 | Frame rate |
| `MICROPLOTTER_CAMERA_QUALITY` | 80 | JPEG quality, 1–100 |
| `MICROPLOTTER_CAMERA_ARGS` | | Extra `rpicam-vid` arguments, e.g. `--hflip --vflip` or `--lens-position 8` |

### GPIO

| Environment variable | Meaning |
| --- | --- |
| `MICROPLOTTER_ESTOP_PIN` | BCM pin of the stop button (see [Motion controllers](./controllers.md#gpio)) |
| `MICROPLOTTER_LED_PIN` | BCM pin of the status LED |

On the Pi these variables are set in a service override:

```ini
# sudo systemctl edit microplotter
[Service]
Environment=MICROPLOTTER_CAMERA_ARGS=--hflip --vflip
Environment=MICROPLOTTER_ESTOP_PIN=17
```

The motion and piezo boards are connected from the web interface or the API
and need no configuration.

## Plot settings

The Export settings are stored as JSON in `settings.json` in the data
directory, shared by every client. On the first start, or when the file is
missing or invalid, they are read from `profiles/microplotter.toml`.

## Machine profiles

A profile is a TOML file in `profiles/` whose keys are `PlotSettings` field
names (see [SVG to G-code](./gcode-export.md#settings)). Profiles are loaded in
the web interface with **File › Load machine profile…** and on the command
line with `--profile`.

```toml
tool_on = "M3 S1000"
tool_off = "M5"
feed_rate = 200.0
bed_width = 100.0
bed_height = 100.0
```

## Python dependencies

| Group | Packages | Installed by |
| --- | --- | --- |
| default | numpy, pyserial, Flask, waitress, Bootstrap-Flask, vpype, vpype-gcode | every installation |
| `desktop` extra | PySide6 | `uv sync --extra desktop`, for the Qt application |
| `pi` extra | gpiozero, lgpio | `pi-setup.sh --gpio` |
| `dev` group | pytest | `uv sync` (development and the tests run during deployment) |
