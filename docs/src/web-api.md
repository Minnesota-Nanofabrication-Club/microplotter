# Web API

The page's scripts use a JSON API under `/api`, which can also be used from
other programs. Errors are returned as `{"error": "message"}` with status 400
(invalid request), 404 (not found), 409 (machine busy, not connected, or no
job) or 503 (no camera frame).

## Endpoints

| Method | Path | Body | Response |
| --- | --- | --- | --- |
| GET | `/api/health` | | `{"ok": true, "version"}` |
| GET | `/api/state?log=<id>` | | Machine and camera state, design revision, and log entries newer than `id` |
| GET | `/api/design` | | Design, settings, groups, job summary and toolpaths |
| POST | `/api/design?name=<file>` | SVG text | The new design |
| PUT | `/api/settings` | Object of `PlotSettings` fields | The rebuilt design |
| GET | `/api/design.gcode` | | The G-code as a file download |
| GET | `/api/profiles` | | Profile names |
| POST | `/api/profiles/<name>` | | The design with the profile's settings |
| GET | `/api/ports` | | `[{"device", "description"}]`, including `sim` |
| POST | `/api/connect` | `{"kind": "grbl", "port", "baud"}` or `{"kind": "duet", "host", "password"}` | `{"ok": true}`; connection happens in the background |
| POST | `/api/disconnect` | | `{"ok": true}` |
| POST | `/api/command` | `{"line"}` | `{"ok": true}`; replies appear in the log |
| POST | `/api/jog` | `{"dx", "dy", "feed"}` | `{"ok": true}` |
| POST | `/api/action/<name>` | | `{"ok": true}` |
| POST | `/api/job` | | `{"ok": true}`; starts the current job |
| GET | `/api/camera/sources` | | `[{"id", "label"}]` |
| PUT | `/api/camera` | `{"source"}` | Camera state |
| GET | `/api/camera/stream.mjpg` | | Motion-JPEG stream |
| GET | `/api/camera/snapshot.jpg` | | JPEG image |

Actions: `home`, `unlock`, `zero` (set work zero), `origin` (move to work
zero), `pause`, `resume`, `stop` (stop the job, or reset when no job runs),
`reset` (soft reset), `jog_cancel`.

## State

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
  "camera": {"source": "rpicam:0", "width": 1280, "height": 720, "fps": 20, "running": true, "viewers": 1, "error": ""},
  "design_revision": 7,
  "log": [{"id": 42, "t": 1764430000.0, "level": "info", "text": "Connected: Grbl 1.1h"}]
}
```

Log levels are `info`, `warn`, `error`, `command` and `machine`. The design
revision increases with every change to the design or settings, so clients
reload `/api/design` when it differs from theirs.

## Design

Toolpaths in `GET /api/design` are in machine millimetres, as flat
coordinate lists:

```json
{
  "revision": 7,
  "name": "design.svg",
  "settings": {"feed_rate": 200.0, "bed_width": 100.0, "...": "..."},
  "groups": ["layer 1", "layer 2"],
  "error": null,
  "job": {
    "summary": "5 paths in 2 group(s); …",
    "warnings": [],
    "bounds": [2.0, 2.0, 18.0, 18.0],
    "lines": 95,
    "groups": ["layer 1", "layer 2"],
    "toolpaths": [{"group": "layer 1", "color": "#ff0000", "points": [2.0, 2.0, 18.0, 2.0]}]
  }
}
```
