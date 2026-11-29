# Web API

The page's scripts use a JSON API under `/api`, which can also be used from
scripts. Errors are returned as `{"error": "message"}` with status 400
(invalid request), 404 (not found), 409 (operation not possible now: not
connected, busy, out of range) or 503 (no camera frame).

## Motion

| Method | Path | Body | Action |
| --- | --- | --- | --- |
| POST | `/api/connect` | `{"kind": "grbl", "port", "baud"}` or `{"kind": "duet", "host", "password"}` | Connect in the background |
| POST | `/api/disconnect` | | Close the connection |
| POST | `/api/jog` | `{"dx", "dy", "dz", "feed"}` | Relative move in mm at mm/min; omitted axes do not move |
| POST | `/api/move` | `{"x", "y", "z", "feed"}` | Move to a work position; omitted axes do not move |
| POST | `/api/zero` | `{"axes": "xyz"}` | Make the current position work zero on the given axes (default `xy`) |
| POST | `/api/action/<name>` | | `home`, `unlock`, `zero` (XY), `origin` (go to X0 Y0), `pause`, `resume`, `stop`, `reset`, `jog_cancel` |
| POST | `/api/command` | `{"line"}` | Send one G-code line or `$` command; replies appear in the log |
| POST | `/api/job` | | Run the program |

With GRBL, jogs and moves are sent as `$J=` jog commands, so soft limits apply
and `jog_cancel` stops them. `stop` decelerates and resets during a job, and
resets immediately otherwise.

## Piezo board

| Method | Path | Body | Action |
| --- | --- | --- | --- |
| GET | `/api/piezo` | | `{"connected", "port", "version", "on", "frequency", "amplitude", "trigger"}` |
| POST | `/api/piezo/connect` | `{"port"}` | Connect (`/dev/piezo`, or `sim`); returns the state |
| POST | `/api/piezo/disconnect` | | Switch the output off and disconnect |
| POST | `/api/piezo/on`, `/api/piezo/off` | | Switch the output |
| POST | `/api/piezo/pulse` | `{"ms"}` | Output on for `ms` milliseconds |
| PUT | `/api/piezo` | `{"frequency", "amplitude", "trigger"}` | Set any of Hz, %, trigger mode; returns the state |
| POST | `/api/piezo/command` | `{"line"}` | Send a raw protocol command; returns `{"reply"}` |

## Program and design

| Method | Path | Body | Response |
| --- | --- | --- | --- |
| GET | `/api/design` | | Source, settings, SVG groups and colours, and the parsed program |
| POST | `/api/design?name=<file>` | File contents | Open an SVG (converted) or G-code file |
| GET | `/api/program` | | Program text |
| PUT | `/api/program` | Program text | Replace the program; returns the design |
| POST | `/api/program/regenerate` | | Rebuild the program from the SVG |
| GET | `/api/program.gcode` | | Program as a file download |
| PUT | `/api/settings` | Object of `PlotSettings` fields | Change settings (an SVG design is regenerated) |
| GET | `/api/profiles` | | Profile names |
| POST | `/api/profiles/<name>` | | Load a profile into the settings |

## State, ports and camera

| Method | Path | Response |
| --- | --- | --- |
| GET | `/api/health` | `{"ok": true, "version"}` |
| GET | `/api/state?log=<id>` | Machine, piezo and camera state, design revision, and log entries newer than `id` |
| GET | `/api/ports` | `[{"device", "description"}]`, with `/dev/grbl`, `/dev/piezo` and `sim` |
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
  "piezo": {"connected": true, "port": "/dev/piezo", "version": "microplotter-piezo 1", "on": false,
            "frequency": 100000.0, "amplitude": 40.0, "trigger": true},
  "camera": {"source": "rpicam:0", "width": 1280, "height": 720, "fps": 20, "running": true, "viewers": 1, "error": ""},
  "design_revision": 7,
  "log": [{"id": 42, "t": 1764430000.0, "level": "info", "text": "Connected: Grbl 1.1h"}]
}
```

Log levels are `info`, `warn`, `error`, `command` and `machine`. The design
revision increases with every change to the program or settings.

The parsed program in `GET /api/design` lists paths in machine millimetres.
`lines` and `steps` run parallel to the points: the source line of each point
and the number of lines sent to the machine up to that line, which job
progress (`job.done`) is compared with.

```json
{
  "revision": 7, "name": "design.svg", "source": "svg", "edited": false,
  "settings": {"feed_rate": 200.0, "...": "..."},
  "groups": ["outline", "circle"], "colors": {"outline": "#000000"}, "svg_warnings": [], "error": null,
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
plotter.piezo_set(frequency=100_000, amplitude=40)
plotter.piezo_pulse(50)
plotter.run(open("pattern.gcode").read())
```

The `curl` equivalent of a move: `curl -X POST -H 'Content-Type: application/json'
-d '{"x": 10, "y": 10}' http://microplotter.local/api/move`.
