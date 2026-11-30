"""The browser user interface, served by the Raspberry Pi.

The application is a Flask app created by :func:`create_app`. It renders one
page (``templates/index.html``) and serves a JSON API (:mod:`.api`) that the
page's scripts call. The design, plot settings, machine connection and camera
live in the server process, so every browser that opens the page shows and
controls the same machine.

Run it with ``microplotter-web`` (see :func:`main`).
"""

from __future__ import annotations

import argparse
import atexit
import logging
import os
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from flask import Flask
from flask_bootstrap import Bootstrap5

from backend import Alignment, Hardware
from backend.machine import MachineService
from backend.machine.gpio import PanelIO
from backend.piezo import PiezoService
from clientSide.camera import Camera
from clientSide.web.design import Design
from clientSide.web.files import Library
from clientSide.web.settings_form import PIEZO_PRESETS, SECTIONS, STAGE_SIZES

REPO_ROOT = Path(__file__).resolve().parents[3]


def app_version() -> str:
    """The deployed git revision if known, otherwise the package version."""
    stamp = REPO_ROOT / "REVISION"
    if stamp.is_file():
        return stamp.read_text().strip()
    try:
        return version("microplotter")
    except PackageNotFoundError:
        return "dev"


def default_data_dir() -> Path:
    """Where settings and the last design are stored: ``$MICROPLOTTER_DATA`` or ``~/.local/share/microplotter``."""
    return Path(os.environ.get("MICROPLOTTER_DATA", Path.home() / ".local/share/microplotter"))


def default_profiles_dir() -> Path:
    """Machine profiles: ``$MICROPLOTTER_PROFILES`` or the repository's ``profiles/`` directory."""
    return Path(os.environ.get("MICROPLOTTER_PROFILES", REPO_ROOT / "profiles"))


def create_app(
    *,
    service: MachineService | None = None,
    piezo: PiezoService | None = None,
    camera: Camera | None = None,
    data_dir: Path | None = None,
    profiles_dir: Path | None = None,
    files_root: Path | None = None,
    gpio: bool = True,
) -> Flask:
    """Create the Flask application and the objects it shares between requests.

    Every argument has a production default; tests pass their own.
    """
    app = Flask(__name__)
    app.config.update(BOOTSTRAP_SERVE_LOCAL=True, MAX_CONTENT_LENGTH=20 * 1024 * 1024)
    Bootstrap5(app)

    profiles = profiles_dir or default_profiles_dir()
    data = data_dir or default_data_dir()
    service = service or MachineService()
    hardware = Hardware(service, piezo or PiezoService(service.message), Alignment(data))
    app.extensions["hardware"] = hardware
    app.extensions["microplotter"] = {
        "hardware": hardware,
        "service": hardware.motion,
        "piezo": hardware.piezo,
        "camera": camera or Camera(),
        "design": Design(data, profiles / "microplotter.toml"),
        "profiles_dir": profiles,
        "library": Library(files_root),
        "version": app_version(),
    }
    if gpio:
        panel = PanelIO(on_stop=hardware.emergency_stop)
        service.subscribe(lambda event, data: panel.show_state(data.state) if event == "status" else None)

    from backend.api import hardware_api
    from clientSide.web.api import api, pages

    app.register_blueprint(pages)
    app.register_blueprint(api, url_prefix="/api")
    app.register_blueprint(hardware_api, url_prefix="/api")
    app.jinja_env.globals.update(
        settings_sections=SECTIONS,
        piezo_presets=PIEZO_PRESETS,
        stage_sizes=STAGE_SIZES,
        app_version=app.extensions["microplotter"]["version"],
    )
    return app


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point ``microplotter-web``."""
    parser = argparse.ArgumentParser(prog="microplotter-web", description="Serve the microplotter web interface.")
    parser.add_argument("--host", default=os.environ.get("MICROPLOTTER_HOST", "0.0.0.0"),
                        help="address to listen on (default: all interfaces)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("MICROPLOTTER_PORT", "8000")),
                        help="TCP port (default: 8000)")
    parser.add_argument("--camera", help="initial camera source: auto, none, test, rpicam:N or v4l2:/dev/videoN")
    parser.add_argument("--data", help="directory for settings and the last design")
    parser.add_argument("--debug", action="store_true",
                        help="use Flask's development server with automatic reloading")
    args = parser.parse_args(argv)

    if args.camera:
        os.environ["MICROPLOTTER_CAMERA"] = args.camera
    if args.data:
        os.environ["MICROPLOTTER_DATA"] = args.data
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    app = create_app()
    shared = app.extensions["microplotter"]
    atexit.register(shared["camera"].close)
    atexit.register(shared["hardware"].shutdown)

    if args.debug:
        app.run(host=args.host, port=args.port, debug=True, threaded=True)
    else:
        from waitress import serve

        # Camera streams hold a thread each for as long as they are open.
        serve(app, host=args.host, port=args.port, threads=16, channel_timeout=30, ident="microplotter")
