"""HTTP endpoints: the page itself (``pages``) and the JSON API under ``/api`` (``api``).

This module serves the design, the program, settings, camera and researcher
files. The hardware routes (motion board, piezo board, alignment, stop) are in
:mod:`backend.api`. Errors are returned as ``{"error": "message"}`` with a 4xx
or 5xx status. The endpoints are listed in ``docs/src/web-api.md``.
"""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify, render_template, request, stream_with_context

from backend.api import body, call, error, hardware
from clientSide.camera import list_sources
from clientSide.gcode import PlotSettings
from clientSide.web.files import FileError

pages = Blueprint("pages", __name__)
api = Blueprint("api", __name__)


def shared(name: str):
    """One of the objects created by :func:`clientSide.web.create_app`."""
    return current_app.extensions["microplotter"][name]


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
    """Everything the page polls for: machine, piezo, alignment, camera, design revision and new log entries."""
    machine = shared("service")
    return jsonify(
        machine=machine.snapshot(),
        piezo=shared("piezo").snapshot(),
        alignment=hardware().alignment.to_dict(),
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


@api.post("/job")
def run_job():
    """Send the program to the machine."""
    design = shared("design")
    if not design.has_program:
        return error("Open an SVG or G-code file first", 409)
    return call(hardware().run_job, design.lines(), design.name or "program")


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
    """The sub-folders and files in a researcher folder; ``?folder=project/sub`` lists a sub-folder."""
    return call(shared("library").files, user, request.args.get("folder", ""))


@api.post("/files/<user>/folders")
def add_folder(user: str):
    """Create a sub-folder: ``{"path": "project"}`` (parents are created too)."""
    return call(shared("library").add_folder, user, str(body().get("path", "")))


@api.post("/files/<user>/save")
def save_to_library(user: str):
    """Store the program or the SVG: ``{"what": "program"|"svg", "name", "folder", "overwrite"}``."""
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
    folder = str(data.get("folder", "")).strip().strip("/")
    path = f"{folder}/{name}" if folder else name
    result = call(shared("library").write, user, path, content.encode("utf-8"), overwrite=bool(data.get("overwrite")))
    if isinstance(result, tuple):
        return result
    shared("service").message(f"Saved {path} to {user}'s files")
    return result


@api.post("/files/<user>/<path:path>/open")
def open_stored_file(user: str, path: str):
    """Open a stored file as the SVG design or the program."""
    try:
        data = shared("library").read(user, path)
    except FileError as exc:
        return error(str(exc), 404)
    return open_text(Path(path).name, data, None)


@api.get("/files/<user>/<path:path>")
def download_file(user: str, path: str):
    """A stored file as a download."""
    try:
        data = shared("library").read(user, path)
    except FileError as exc:
        return error(str(exc), 404)
    return Response(data, mimetype="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{Path(path).name}"'})


@api.put("/files/<user>/<path:path>")
def upload_file(user: str, path: str):
    """Store the request body as a file (its folder is created if needed); ``?overwrite=1`` replaces a file."""
    overwrite = request.args.get("overwrite") == "1"
    return call(shared("library").write, user, path, request.get_data(), overwrite=overwrite)


@api.delete("/files/<user>/<path:path>")
def delete_file(user: str, path: str):
    """Delete a stored file or an empty sub-folder."""
    return call(shared("library").delete, user, path)
