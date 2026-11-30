"""HTTP endpoints: the page itself (``pages``) and the JSON API under ``/api`` (``api``).

Errors are returned as ``{"error": "message"}`` with a 4xx or 5xx status.
The endpoints are listed in ``docs/src/web-api.md``.
"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, render_template, request, stream_with_context

from clientSide.camera import list_sources
from clientSide.gcode import PlotSettings
from clientSide.gcode.grbl import list_ports
from clientSide.machine import MachineError
from clientSide.piezo import PiezoError
from clientSide.web.files import FileError

pages = Blueprint("pages", __name__)
api = Blueprint("api", __name__)

DEFAULT_FEED = 500.0


def shared(name: str):
    """One of the objects created by :func:`clientSide.web.create_app`."""
    return current_app.extensions["microplotter"][name]


def error(message: str, status: int = 400) -> tuple[Response, int]:
    """A JSON error response."""
    return jsonify(error=message), status


def body() -> dict:
    """The request's JSON object, or an empty dict."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def number(data: dict, key: str, default: float | None = None) -> float | None:
    """A numeric field of a request body; raises ``ValueError`` naming the field if it is not a number."""
    value = data.get(key, default)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a number") from None


def call(fn, *args, **kwargs):
    """Call a machine, piezo or file operation, turning its errors into 409 responses."""
    try:
        result = fn(*args, **kwargs)
    except (MachineError, PiezoError, FileError, ValueError) as exc:
        return error(str(exc), 409)
    return jsonify(result if isinstance(result, (dict, list)) else {"ok": True})


def design_response():
    """The design as JSON."""
    return jsonify(shared("design").to_dict())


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
    """Everything the page polls for: machine, piezo, camera, design revision and new log entries."""
    machine = shared("service")
    return jsonify(
        machine=machine.snapshot(),
        piezo=shared("piezo").snapshot(),
        camera=shared("camera").info(),
        design_revision=shared("design").revision,
        log=machine.log_since(request.args.get("log", default=0, type=int)),
    )


@api.get("/design")
def get_design():
    """The design: source, settings, SVG groups and the parsed program."""
    return design_response()


def open_text(name: str, data: bytes, kind: str | None):
    """Open file contents as an SVG design or a G-code program; ``kind`` None detects it."""
    design = shared("design")
    try:
        text = data.decode("utf-8-sig")
        if kind == "svg":
            design.open_svg(name, text)
        elif kind == "gcode":
            design.open_gcode(name, text)
        else:
            design.open(name, text)
    except (UnicodeDecodeError, ValueError) as exc:
        return error(f"Cannot open {name}: {exc}")
    shared("service").message(f"Opened {name}")
    return design_response()


@api.post("/design")
def open_file():
    """Open the request body as a file: ``?name=<file>&kind=svg|gcode`` (kind optional)."""
    name = Path(request.args.get("name", "design.svg")).name
    return open_text(name, request.get_data(), request.args.get("kind"))


@api.post("/convert")
def convert():
    """Convert the SVG with the current settings, replacing the program."""
    try:
        shared("design").convert()
    except ValueError as exc:
        return error(str(exc), 409)
    shared("service").message("Converted the SVG to G-code")
    return design_response()


@api.get("/svg")
def get_svg():
    """The SVG, sized so the placement transform positions it on the stage (for the preview)."""
    svg = shared("design").svg_for_preview()
    if svg is None:
        return error("No SVG loaded", 404)
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "no-store"})


@api.get("/design.svg")
def download_svg():
    """The original SVG as a file download."""
    design = shared("design")
    if design.svg is None:
        return error("No SVG loaded", 404)
    return Response(design.svg, mimetype="image/svg+xml",
                    headers={"Content-Disposition": f'attachment; filename="{design.svg_name or "design.svg"}"'})


@api.get("/program")
def get_program():
    """The program text."""
    return Response(shared("design").program, mimetype="text/plain")


@api.put("/program")
def put_program():
    """Replace the program text with the request body."""
    try:
        shared("design").set_program(request.get_data().decode("utf-8"))
    except UnicodeDecodeError:
        return error("the program must be UTF-8 text")
    return design_response()


@api.get("/program.gcode")
def download_program():
    """The program as a file download."""
    design = shared("design")
    if not design.program.strip():
        return error("No program loaded", 404)
    filename = Path(design.name or "program").with_suffix(".gcode").name
    shared("service").message(f"Saved {filename}")
    return Response(design.program, mimetype="text/plain",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@api.put("/settings")
def put_settings():
    """Change plot settings; an unedited conversion of the SVG is updated."""
    try:
        shared("design").update_settings(body())
    except (ValueError, TypeError) as exc:
        return error(str(exc))
    return design_response()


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
    return design_response()


@api.get("/ports")
def ports():
    """Serial ports on the Pi, with the udev aliases and the simulators."""
    found = [{"device": device, "description": description} for device, description in list_ports()]
    for alias, description in (("/dev/piezo", "Piezo board (Pico)"), ("/dev/grbl", "GRBL board")):
        if Path(alias).exists():
            found.insert(0, {"device": alias, "description": description})
    found.append({"device": "sim", "description": "Simulator"})
    return jsonify(found)


@api.post("/connect")
def connect():
    """Connect to a GRBL or Duet board."""
    data = body()
    kind = data.get("kind", "grbl")
    if kind == "grbl":
        if not data.get("port"):
            return error("Choose a serial port first")
        try:
            baud = int(data.get("baud", 115200))
        except (TypeError, ValueError):
            return error("Baud rate must be a number")
        return call(shared("service").connect, "grbl", port=str(data["port"]), baud=baud)
    if kind == "duet":
        if not data.get("host"):
            return error("Enter the Duet's address first")
        return call(shared("service").connect, "duet", host=str(data["host"]), password=str(data.get("password", "")))
    return error(f"Unknown board type {kind!r}")


@api.post("/disconnect")
def disconnect():
    """Close the machine connection."""
    return call(shared("service").disconnect)


@api.post("/command")
def command():
    """Send one G-code line or ``$`` command."""
    line = str(body().get("line", "")).strip()
    if not line:
        return error("Empty command")
    return call(shared("service").command, line)


@api.post("/jog")
def jog():
    """Relative move: ``{"dx", "dy", "dz", "feed"}`` in mm and mm/min; omitted axes do not move."""
    data = body()
    try:
        dx, dy, dz = (number(data, key, 0.0) for key in ("dx", "dy", "dz"))
        feed = number(data, "feed", DEFAULT_FEED)
    except ValueError as exc:
        return error(str(exc))
    if feed <= 0:
        return error("feed must be positive")
    return call(shared("service").jog, dx, dy, dz, feed)


@api.post("/move")
def move():
    """Absolute move in work coordinates: ``{"x", "y", "z", "feed"}``; omitted axes do not move."""
    data = body()
    try:
        x, y, z = (number(data, key) for key in ("x", "y", "z"))
        feed = number(data, "feed", DEFAULT_FEED)
    except ValueError as exc:
        return error(str(exc))
    if x is None and y is None and z is None:
        return error("give at least one of x, y, z")
    if feed <= 0:
        return error("feed must be positive")
    return call(shared("service").move_to, x, y, z, feed)


@api.post("/zero")
def zero():
    """Make the current position work zero: ``{"axes": "xyz"}`` (default ``"xy"``)."""
    return call(shared("service").set_zero, str(body().get("axes", "xy")))


@api.post("/action/<name>")
def action(name: str):
    """A named machine action (see :meth:`MachineService.action`)."""
    return call(shared("service").action, name)


@api.post("/job")
def run_job():
    """Send the program to the machine."""
    design = shared("design")
    if not design.has_program:
        return error("Open an SVG or G-code file first", 409)
    return call(shared("service").run_job, design.lines(), design.name or "program")


@api.get("/piezo")
def piezo_state():
    """Piezo board connection and state."""
    return jsonify(shared("piezo").snapshot())


@api.post("/piezo/connect")
def piezo_connect():
    """Connect to the piezo board: ``{"port"}`` (``/dev/piezo``, or ``sim``); returns its state."""
    port = str(body().get("port", "")).strip()
    if not port:
        return error("Choose the piezo board's port first")

    def connect_and_report():
        """Connect, then return the board state."""
        shared("piezo").connect(port)
        return shared("piezo").snapshot()

    return call(connect_and_report)


@api.post("/piezo/disconnect")
def piezo_disconnect():
    """Stop the output and disconnect the piezo board."""
    return call(shared("piezo").disconnect)


@api.post("/piezo/on")
def piezo_on():
    """Switch the piezo output on."""
    return call(shared("piezo").on)


@api.post("/piezo/off")
def piezo_off():
    """Switch the piezo output off."""
    return call(shared("piezo").off)


@api.post("/piezo/pulse")
def piezo_pulse():
    """Request output for ``{"ms"}`` whole milliseconds (1 to 60000)."""
    try:
        ms = number(body(), "ms")
    except ValueError as exc:
        return error(str(exc))
    if ms is None:
        return error("give the pulse length in ms")
    return call(shared("piezo").pulse, ms)


@api.put("/piezo")
def piezo_configure():
    """Set any of ``{"frequency", "amplitude", "mode"}`` (Hz, %, ``direct``/``loopback``/``external``)."""
    data = body()
    try:
        frequency, amplitude = number(data, "frequency"), number(data, "amplitude")
    except ValueError as exc:
        return error(str(exc))
    mode = data.get("mode")

    def configure_and_report():
        """Apply the settings, then return the board state."""
        shared("piezo").configure(frequency, amplitude, mode)
        return shared("piezo").snapshot()

    return call(configure_and_report)


@api.post("/piezo/command")
def piezo_command():
    """Send a raw firmware command: ``{"line"}``; returns ``{"reply"}``."""
    line = str(body().get("line", "")).strip()
    if not line:
        return error("Empty command")
    return call(lambda: {"reply": shared("piezo").command(line)})


@api.get("/camera/sources")
def camera_sources():
    """Cameras attached to the Pi."""
    return jsonify(list_sources())


@api.put("/camera")
def select_camera():
    """Switch the shared camera to another source (``null`` for none)."""
    try:
        shared("camera").select(body().get("source"))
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


@api.get("/users")
def users():
    """Researcher folders on the microplotter."""
    return jsonify(shared("library").users())


@api.post("/users")
def add_user():
    """Create a researcher folder: ``{"name"}``."""
    name = str(body().get("name", "")).strip()

    def add_and_list():
        """Create the folder, then return every researcher name."""
        shared("library").add_user(name)
        return {"users": shared("library").users()}

    return call(add_and_list)


@api.get("/files/<user>")
def list_files(user: str):
    """The files in a researcher folder."""
    return call(shared("library").files, user)


@api.get("/files/<user>/<name>")
def download_file(user: str, name: str):
    """A stored file as a download."""
    try:
        data = shared("library").read(user, name)
    except FileError as exc:
        return error(str(exc), 404)
    return Response(data, mimetype="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api.put("/files/<user>/<name>")
def upload_file(user: str, name: str):
    """Store the request body as a file; ``?overwrite=1`` replaces an existing file."""
    overwrite = request.args.get("overwrite") == "1"
    return call(shared("library").write, user, name, request.get_data(), overwrite=overwrite)


@api.delete("/files/<user>/<name>")
def delete_file(user: str, name: str):
    """Delete a stored file."""
    return call(shared("library").delete, user, name)


@api.post("/files/<user>/<name>/open")
def open_stored_file(user: str, name: str):
    """Open a stored file as the SVG design or the program."""
    try:
        data = shared("library").read(user, name)
    except FileError as exc:
        return error(str(exc), 404)
    return open_text(name, data, None)


@api.post("/files/<user>/save")
def save_to_library(user: str):
    """Store the program or the SVG: ``{"what": "program"|"svg", "name", "overwrite"}``."""
    data = body()
    design = shared("design")
    what = data.get("what", "program")
    if what == "svg":
        if design.svg is None:
            return error("No SVG loaded", 409)
        content = design.svg
    else:
        if not design.program.strip():
            return error("No program loaded", 409)
        content = design.program
    name = str(data.get("name", "")).strip()
    result = call(shared("library").write, user, name, content.encode("utf-8"), overwrite=bool(data.get("overwrite")))
    if isinstance(result, tuple):
        return result
    shared("service").message(f"Saved {name} to {user}'s files")
    return result
