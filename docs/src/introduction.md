# Microplotter software

The microplotter is an XY stage that deposits material through a
piezo-actuated micropipette. Its software converts SVG designs to G-code,
controls the motion board, and shows a live camera image for alignment.

The software runs on a Raspberry Pi 4 attached to the machine and is used
through a web browser. Its central object is a G-code program, opened from a
file or generated from an SVG design, which can be previewed, edited and run.
The Pi serves the interface at `http://microplotter.local` and, on its
Ethernet port, at `http://10.42.0.1`. A Qt desktop application with SVG export
and GRBL control is also included.

## Components

```text
 browser ── HTTP ──► Raspberry Pi 4
                      microplotter-web (Flask, port 80)
                        ├─ SVG → G-code         clientSide.gcode
                        ├─ hardware backend     backend.Hardware (routes in backend.api)
                        │   ├─ machine control  backend.machine ── USB serial ──► Arduino + GRBL 1.1
                        │   │                                       └ Ethernet ──────► Duet 3 (planned)
                        │   ├─ piezo control    backend.piezo ──── USB serial ──► Pico on the piezo board
                        │   └─ alignment        backend.alignment (start offset from a marker)
                        └─ camera stream        clientSide.camera ─── CSI / USB ────► camera
```

| Package | Contents |
| --- | --- |
| `clientSide.gcode` | SVG parsing, placement, path ordering, G-code generation, reading G-code back for the preview, and the `microplotter-gcode` command-line tool |
| `backend` | `Hardware`: one object owning the motion board, the piezo board and the alignment offset; its HTTP routes (`backend.api`) |
| `backend.machine` | The `Controller` interface, the GRBL and Duet controllers, the GRBL serial protocol, a GRBL simulator, the worker thread shared by web clients, and optional GPIO |
| `backend.alignment` | The start offset from an alignment marker to the work zero |
| `backend.piezo` | The piezo board's Pico: serial protocol, simulator and shared service |
| `clientSide.camera` | Camera discovery and Motion-JPEG capture through `rpicam-vid` or `ffmpeg` |
| `clientSide.client` | Python client for the web API, for scripts |
| `clientSide.web` | The Flask application: page templates, static files, and the design, file and camera API |
| `clientSide.ui` | The Qt desktop application (optional `desktop` extra) |

## Contents

- [Using the web interface](./user-guide.md) describes every panel, menu and shortcut.
- [Raspberry Pi](./raspberry-pi.md), [Networking](./networking.md) and
  [Configuration](./configuration.md) cover installing and configuring the Pi.
- [SVG to G-code](./gcode-export.md), [Motion controllers](./controllers.md),
  [Piezo board](./piezo.md), [Camera](./camera.md) and [Web API](./web-api.md)
  are the technical reference.
- [Development and deployment](./development.md) covers the repository, the
  `make` targets and the release process.
