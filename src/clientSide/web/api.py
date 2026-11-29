"""HTTP endpoints: the page itself (``pages``) and the JSON API under ``/api`` (``api``).

Errors are returned as ``{"error": "message"}`` with a 4xx status.

=======  ===========================  ==============================================
Method   Path                         Purpose
=======  ===========================  ==============================================
GET      /api/health                  liveness and version (used by the deploy script)
GET      /api/state?log=<id>          machine state, camera state, design revision,
                                      and log entries newer than ``id``
GET      /api/design                  design, settings, job summary and toolpaths
POST     /api/design?name=<file>      upload an SVG (request body) as the new design
PUT      /api/settings                change plot settings (JSON object of fields)
GET      /api/design.gcode            download the job's G-code
GET      /api/profiles                names of the machine profiles
POST     /api/profiles/<name>         load a profile into the settings
GET      /api/ports                   serial ports, plus ``sim`` (the simulator)
POST     /api/connect                 ``{"kind": "grbl", "port", "baud"}`` or
                                      ``{"kind": "duet", "host", "password"}``
POST     /api/disconnect
POST     /api/command                 ``{"line": "..."}``: one G-code line or ``$`` command
POST     /api/jog                     ``{"dx", "dy", "feed"}``: relative move in mm, mm/min
POST     /api/action/<name>           home, unlock, zero, origin, pause, resume,
                                      stop, reset, jog_cancel
POST     /api/job                     send the current job to the machine
GET      /api/camera/sources          cameras attached to the Pi
PUT      /api/camera                  ``{"source": id}``: switch camera
GET      /api/camera/stream.mjpg      live Motion-JPEG stream
GET      /api/camera/snapshot.jpg     the current frame
=======  ===========================  ==============================================
"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, render_template, request, stream_with_context

from clientSide.camera import list_sources
from clientSide.gcode import PlotSettings
from clientSide.gcode.grbl import list_ports
from clientSide.machine import MachineError

pages = Blueprint("pages", __name__)
api = Blueprint("api", __name__)


def shared(name: str):
    """One of the objects created by :func:`clientSide.web.create_app`."""
    return current_app.extensions["microplotter"][name]


def error(message: str, status: int = 400) -> tuple[Response, int]:
    """A JSON error response."""
    return jsonify(error=message), status


def machine_call(fn, *args, **kwargs):
    """Call a :class:`MachineService` method, turning its errors into 409 responses."""
    try:
        fn(*args, **kwargs)
    except (MachineError, ValueError) as exc:
        return error(str(exc), 409)
    return jsonify(ok=True)


@api.errorhandler(413)
def too_large(_exc):
    """Uploads over ``MAX_CONTENT_LENGTH`` (20 MB)."""
    return error("file too large (20 MB maximum)", 413)


@pages.get("/")
def index():
    """The application page."""
    return render_template("index.html")


@api.get("/health")
def health():
    """Liveness check used by ``deploy/activate-release.sh``."""
    return jsonify(ok=True, version=shared("version"))


@api.get("/state")
def state():
    """Everything the page polls for: machine, camera, design revision and new log entries."""
    machine = shared("service")
    last = request.args.get("log", default=0, type=int)
    return jsonify(
        machine=machine.snapshot(),
        camera=shared("camera").info(),
        design_revision=shared("design").revision,
        log=machine.log_since(last),
    )


@api.get("/design")
def get_design():
    """The design, settings and job."""
    return jsonify(shared("design").to_dict())


@api.post("/design")
def upload_design():
    """Replace the design with the SVG in the request body."""
    name = Path(request.args.get("name", "design.svg")).name
    try:
        text = request.get_data().decode("utf-8-sig")
        shared("design").load(name, text)
    except (UnicodeDecodeError, ValueError) as exc:
        return error(f"Cannot open {name}: {exc}")
    shared("service").message(f"Opened {name}")
    return jsonify(shared("design").to_dict())


@api.put("/settings")
def put_settings():
    """Change plot settings; the body is a JSON object of :class:`PlotSettings` fields."""
    changes = request.get_json(silent=True)
    if not isinstance(changes, dict):
        return error("expected a JSON object of settings")
    try:
        shared("design").update_settings(changes)
    except (ValueError, TypeError) as exc:
        return error(str(exc))
    return jsonify(shared("design").to_dict())


@api.get("/design.gcode")
def download_gcode():
    """The current job as a G-code file download."""
    design = shared("design")
    if design.job is None or not design.job.toolpaths:
        return error("Open an SVG design first", 404)
    filename = Path(design.name or "design").with_suffix(".gcode").name
    shared("service").message(f"Exported {filename}: {design.job.summary()}")
    return Response(design.job.text(), mimetype="text/plain",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@api.get("/profiles")
def get_profiles():
    """Names of the ``*.toml`` machine profiles."""
    directory = shared("profiles_dir")
    return jsonify(sorted(p.stem for p in directory.glob("*.toml")) if directory.is_dir() else [])


@api.post("/profiles/<name>")
def load_profile(name: str):
    """Replace the settings with a machine profile."""
    path = shared("profiles_dir") / f"{Path(name).name}.toml"
    if not path.is_file():
        return error(f"No profile named {name}", 404)
    try:
        shared("design").update_settings(PlotSettings.from_toml(path).to_dict())
    except (OSError, ValueError) as exc:
        return error(str(exc))
    shared("service").message(f"Loaded profile {name}")
    return jsonify(shared("design").to_dict())


@api.get("/ports")
def ports():
    """Serial ports on the Pi, with the udev alias and the simulator."""
    found = [{"device": device, "description": description} for device, description in list_ports()]
    if Path("/dev/grbl").exists():
        found.insert(0, {"device": "/dev/grbl", "description": "GRBL board"})
    found.append({"device": "sim", "description": "Simulator"})
    return jsonify(found)


@api.post("/connect")
def connect():
    """Connect to a GRBL or Duet board."""
    params = request.get_json(silent=True) or {}
    kind = params.get("kind", "grbl")
    if kind == "grbl":
        if not params.get("port"):
            return error("Choose a serial port first")
        try:
            baud = int(params.get("baud", 115200))
        except (TypeError, ValueError):
            return error("Baud rate must be a number")
        return machine_call(shared("service").connect, "grbl", port=str(params["port"]), baud=baud)
    if kind == "duet":
        if not params.get("host"):
            return error("Enter the Duet's address first")
        return machine_call(shared("service").connect, "duet", host=str(params["host"]),
                            password=str(params.get("password", "")))
    return error(f"Unknown board type {kind!r}")


@api.post("/disconnect")
def disconnect():
    """Close the machine connection."""
    return machine_call(shared("service").disconnect)


@api.post("/command")
def command():
    """Send one G-code line or ``$`` command."""
    line = str((request.get_json(silent=True) or {}).get("line", "")).strip()
    if not line:
        return error("Empty command")
    return machine_call(shared("service").command, line)


@api.post("/jog")
def jog():
    """Relative move of the head."""
    body = request.get_json(silent=True) or {}
    try:
        dx, dy, feed = float(body.get("dx", 0)), float(body.get("dy", 0)), float(body.get("feed", 500))
    except (TypeError, ValueError):
        return error("dx, dy and feed must be numbers")
    if feed <= 0:
        return error("Feed must be positive")
    return machine_call(shared("service").jog, dx, dy, feed)


@api.post("/action/<name>")
def action(name: str):
    """A named machine action (see :meth:`MachineService.action`)."""
    return machine_call(shared("service").action, name)


@api.post("/job")
def run_job():
    """Send the current job to the machine."""
    design = shared("design")
    if design.job is None or not design.job.toolpaths:
        return error("Open an SVG design first", 409)
    return machine_call(shared("service").run_job, list(design.job.gcode), design.name or "design")


@api.get("/camera/sources")
def camera_sources():
    """Cameras attached to the Pi."""
    return jsonify(list_sources())


@api.put("/camera")
def select_camera():
    """Switch the shared camera to another source (``null`` for none)."""
    source = (request.get_json(silent=True) or {}).get("source")
    try:
        shared("camera").select(source)
    except ValueError as exc:
        return error(str(exc))
    return jsonify(shared("camera").info())


@api.get("/camera/stream.mjpg")
def camera_stream():
    """Live camera as ``multipart/x-mixed-replace`` JPEG frames."""
    camera = shared("camera")
    if camera.source is None:
        return error("No camera selected", 404)

    def parts():
        """Frames wrapped as parts of a multipart response."""
        for frame in camera.frames():
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")

    return Response(stream_with_context(parts()), mimetype="multipart/x-mixed-replace; boundary=frame",
                    headers={"Cache-Control": "no-store"})


@api.get("/camera/snapshot.jpg")
def camera_snapshot():
    """The current camera frame as a JPEG download."""
    camera = shared("camera")
    frame = camera.snapshot() if camera.source else None
    if frame is None:
        return error(camera.error or "No camera frame", 503)
    return Response(frame, mimetype="image/jpeg",
                    headers={"Cache-Control": "no-store",
                             "Content-Disposition": 'attachment; filename="snapshot.jpg"'})
