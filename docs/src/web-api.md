# Web API

The page's scripts use a JSON API under `/api`, which can also be used from
scripts. Errors are returned as `{"error": "message"}` with status 400
(invalid request), 404 (not found), 409 (operation not possible now: not
connected, busy, out of range) or 503 (no camera frame).

## Hardware (backend)

The motion board, the piezo board and the alignment offset are served by the
`backend` package (`src/backend/api.py`), which calls one `backend.Hardware`
object. The same object can be used directly from Python on the Pi (see
`src/backend/__init__.py`).

| Method | Path | Body | Action |
| --- | --- | --- | --- |
| GET | `/api/hardware` | | `{"motion", "piezo", "alignment"}` in one object |
| POST | `/api/stop` | `{"immediate": true}` optional | Stop the job (decelerating) or reset the motion board, **and** switch the piezo off; `immediate` soft-resets at once. Works with either board disconnected |

### Motion board (GRBL now, Duet 3 later)

| Method | Path | Body | Action |
| --- | --- | --- | --- |
| GET | `/api/motion` | | Connection, state, position and job (the `machine` part of `/api/state`) |
| GET | `/api/motion/ports` | | `[{"device", "description"}]`, with `/dev/grbl`, `/dev/piezo` and `sim` |
| POST | `/api/motion/connect` | `{"kind": "grbl", "port", "baud"}` or `{"kind": "duet", "host", "password"}` | Connect in the background |
| POST | `/api/motion/disconnect` | | Close the connection |
| POST | `/api/motion/jog` | `{"dx", "dy", "dz", "feed"}` | Relative move in mm at mm/min; omitted axes do not move |
| POST | `/api/motion/move` | `{"x", "y", "z", "feed"}` | Move to a work position; omitted axes do not move |
| POST | `/api/motion/zero` | `{"axes": "xyz"}` | Make the current position work zero on the given axes (default `xy`) |
| POST | `/api/motion/position` | `{"x", "y", "z"}` | Give the current position these work coordinates (`G10 L20 P1`); omitted axes keep their offset |
| POST | `/api/motion/<action>` | | `home`, `unlock`, `origin` (go to X0 Y0), `pause`, `resume`, `stop`, `reset`, `jog_cancel` |
| POST | `/api/motion/command` | `{"line"}` | Send one G-code line or `$` command; replies appear in the log |
| POST | `/api/job` | | Run the loaded program |

With GRBL, jogs and moves are sent as `$J=` jog commands, so soft limits apply
and `jog_cancel` stops them. `stop` decelerates and resets during a job, and
resets immediately otherwise. These routes switch only the motion board; use
`/api/stop` to stop the piezo as well.

The original un-prefixed paths (`/api/connect`, `/api/disconnect`,
`/api/jog`, `/api/move`, `/api/zero`, `/api/command`, `/api/ports`,
`/api/action/<name>`) still answer, for older scripts.

### Piezo board

| Method | Path | Body | Action |
| --- | --- | --- | --- |
| GET | `/api/piezo` | | `{"connected", "port", "version", "mode", "on", "requested", "trigger_high", "frequency", "amplitude", "pulse_ms", "fault"}` |
| POST | `/api/piezo/connect` | `{"port"}` | Connect (`/dev/piezo`, or `sim`); returns the state |
| POST | `/api/piezo/disconnect` | | Stop the output and disconnect |
| POST | `/api/piezo/on`, `/api/piezo/off` | | Request output / stop it |
| POST | `/api/piezo/pulse` | `{"ms"}` | Output for 1–60000 whole milliseconds |
| PUT | `/api/piezo` | `{"frequency", "amplitude", "mode"}` | Set any of Hz (10 000–1 000 000), % and `direct`/`loopback`/`external`; returns the state |
| POST | `/api/piezo/command` | `{"line"}` | Send a firmware command; returns `{"reply"}` |

`on` is whether the amplifier is enabled now; `requested` whether output was
requested (in external mode it waits for the trigger).

### Alignment

The *start offset* is where the design's origin (X0 Y0) lies relative to an
alignment marker on the substrate: work zero = marker + offset. It is stored
on the Pi (`alignment.json` in the data directory) and shared by all browsers.

| Method | Path | Body | Action |
| --- | --- | --- | --- |
| GET | `/api/alignment` | | `{"offset_x", "offset_y", "marker": [x, y]}`; `marker` is the marker in work coordinates (`-offset`) |
| PUT | `/api/alignment` | `{"offset_x", "offset_y"}` | Change the offset (mm, ±1000; either may be omitted) |
| POST | `/api/alignment/zero` | | The tip is on the marker: set the XY work zero to marker + offset. Returns the work position given to the tip, `{"x": -offset_x, "y": -offset_y}` |
| POST | `/api/alignment/goto` | `{"feed"}` optional | Move the tip back to the marker to check the zero |

Both POSTs answer 409 when the motion board is not connected or a job is running.

## Program and design

| Method | Path | Body | Response |
| --- | --- | --- | --- |
| GET | `/api/design` | | Program source and state, settings, the SVG's groups, colours, warnings and placement, and the parsed program |
| POST | `/api/design?name=<file>&kind=svg\|gcode` | File contents | Open an SVG design or a G-code program (`kind` optional: detected from the name and content) |
| POST | `/api/convert` | | Convert the SVG with the current settings, replacing the program |
| GET | `/api/program` | | Program text |
| PUT | `/api/program` | Program text | Replace the program; returns the design |
| GET | `/api/program.gcode` | | Program as a file download |
| GET | `/api/svg` | | The SVG sized for the preview (`width`/`height` set to its page size in pixels) |
| GET | `/api/design.svg` | | The original SVG as a file download |
| PUT | `/api/settings` | Object of `PlotSettings` fields | Change settings; an unedited conversion is updated, an edited or opened program is marked stale |
| GET | `/api/profiles` | | Profile names |
| POST | `/api/profiles/<name>` | | Load a profile into the settings |

## Files on the microplotter

Each researcher has a folder, and inside it any number of project folders
(nested up to 6 deep). `<path>` is relative to the researcher folder, with `/`
between folders, e.g. `wafer-12/run3.gcode`.

| Method | Path | Body | Action |
| --- | --- | --- | --- |
| GET | `/api/users` | | Researcher folder names |
| POST | `/api/users` | `{"name"}` | Create a researcher folder; returns `{"users"}` |
| GET | `/api/files/<user>?folder=<path>` | | Folders first, then files: `[{"name", "path", "kind", "size", "modified"}]`, kind `folder`, `svg`, `gcode` or `other` (a folder's `size` is its number of entries). Without `folder`, the researcher folder itself |
| POST | `/api/files/<user>/folders` | `{"path"}` | Create a project folder (and missing parents) |
| GET | `/api/files/<user>/<path>` | | Download a file |
| PUT | `/api/files/<user>/<path>?overwrite=1` | File contents | Store a file, creating its folder if needed (`overwrite=1` replaces an existing one) |
| DELETE | `/api/files/<user>/<path>` | | Delete a file or an empty folder |
| POST | `/api/files/<user>/<path>/open` | | Open a stored file as the SVG or the program; returns the design |
| POST | `/api/files/<user>/save` | `{"what": "program"\|"svg", "name", "folder", "overwrite"}` | Store the current program or SVG in `folder` (default: the researcher folder) |

Folders are `$MICROPLOTTER_FILES/<user>` (on the Pi `/home/plotter/<user>`)
and are recognised by the marker file `.microplotter-files`.

## State, ports and camera

| Method | Path | Response |
| --- | --- | --- |
| GET | `/api/health` | `{"ok": true, "version"}` |
| GET | `/api/state?log=<id>` | Machine, piezo, alignment and camera state, design revision, and log entries newer than `id` |
| GET | `/api/camera/sources` | `[{"id", "label"}]` |
| PUT | `/api/camera` | `{"source"}` selects a camera; returns the camera state |
| GET | `/api/camera/stream.mjpg` | Motion-JPEG stream |
| GET | `/api/camera/snapshot.jpg` | JPEG image |

`GET /api/state` is polled by the page four times a second:

```json
{
  "machine": {
    "connected": true,
    "connection": {"kind": "grbl", "port": "/dev/grbl", "baud": 115200},
    "info": "Grbl 1.1h ['$' for help]",
    "busy": false,
    "status": {"state": "idle", "detail": "Idle", "wpos": [10.0, 5.0, 0.0], "mpos": [10.0, 5.0, 0.0]},
    "job": {"name": "design.svg", "done": 120, "total": 480, "running": true, "result": null}
  },
  "piezo": {"connected": true, "port": "/dev/piezo", "version": "Piezo Rev C controller (Pico H)", "mode": "external",
            "on": false, "requested": true, "trigger_high": false, "frequency": 440000.0, "amplitude": 5.0,
            "pulse_ms": null, "fault": null},
  "alignment": {"offset_x": 2.0, "offset_y": 1.5, "marker": [-2.0, -1.5]},
  "camera": {"source": "rpicam:0", "width": 1280, "height": 720, "fps": 20, "running": true, "viewers": 1, "error": ""},
  "design_revision": 7,
  "log": [{"id": 42, "t": 1764430000.0, "level": "info", "text": "Connected: Grbl 1.1h"}]
}
```

Log levels are `info`, `warn`, `error`, `command` and `machine`. The design
revision increases with every change to the program or settings.

`svg` is null when no SVG is loaded; its `placement` maps SVG pixels to stage
millimetres (`x_mm = a·x + e`, `y_mm = d·y + f`), and `placement.bounds` is the
whole design's bounding box on the stage in mm, where the preview draws its
resize handles. Dragging the handles sends `PUT /api/settings` with
`scale_mode: "physical"`, `align: "bbox"`, `scale = |a| · k · 96 / 25.4`
(`k` the resize factor) and `offset_x`/`offset_y` = the new box's lower-left
corner. `stale` is true when the
SVG or the settings changed after the program was converted. The parsed
program lists paths in machine millimetres.
`lines` and `steps` run parallel to the points: the source line of each point
and the number of lines sent to the machine up to that line, which job
progress (`job.done`) is compared with.

```json
{
  "revision": 7, "name": "design.gcode", "source": "svg", "edited": false, "stale": false,
  "settings": {"flavor": "grbl", "feed_rate": 200.0, "...": "..."},
  "svg": {"name": "design.svg", "groups": ["outline", "circle"], "colors": {"outline": "#000000"}, "warnings": [],
          "placement": {"a": 0.2646, "d": -0.2646, "e": 0.0, "f": 20.0, "page": [75.59, 75.59],
                        "bounds": [2.0, 2.0, 18.0, 18.0]}},
  "program": {
    "summary": "6 paths in 2 group(s); …", "groups": ["outline", "circle"],
    "bounds": [2.0, 2.0, 18.0, 18.0], "z_range": null,
    "line_count": 109, "step_count": 99, "pauses": [57],
    "warnings": [{"line": 12, "message": "feed move before any F word"}],
    "paths": [{"kind": "draw", "group": "outline", "points": [5, 5, 5, 15], "lines": [14, 15], "steps": [12, 13]}]
  }
}
```

## Python client

`clientSide/client.py` wraps the API using only the standard library, so it
can be copied to any computer:

```python
from clientSide.client import Microplotter

plotter = Microplotter("http://microplotter.local")
plotter.connect("/dev/grbl")
plotter.home()
plotter.move(x=10, y=10, z=0)          # waits until the machine is idle
plotter.jog(dz=-0.2)
plotter.zero("z")
plotter.piezo_connect("/dev/piezo")
plotter.piezo_set(frequency=440_000, amplitude=5, mode="direct")
plotter.piezo_pulse(50)
plotter.set_offset(2.0, 1.5)           # design origin 2 mm right of and 1.5 mm above the marker
plotter.zero_at_marker()               # with the tip on the marker
plotter.run(open("pattern.gcode").read())
plotter.stop()                         # motion and piezo
```

The `curl` equivalent of a move: `curl -X POST -H 'Content-Type: application/json'
-d '{"x": 10, "y": 10}' http://microplotter.local/api/motion/move`.
