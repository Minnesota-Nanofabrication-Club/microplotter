"""Web UI served from the Raspberry Pi: ``microplotter-web`` / ``python -m clientSide.web``.

    uv run microplotter-web                         # on the Pi (port 80 via systemd)
    uv run microplotter-web --port 8000 --camera test --reload   # laptop development
"""

from __future__ import annotations

import argparse
import logging
import os


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="microplotter-web", description="Microplotter web server")
    p.add_argument("--host", default=os.environ.get("MICROPLOTTER_HOST", "0.0.0.0"))
    p.add_argument("--port", type=int, default=int(os.environ.get("MICROPLOTTER_PORT", "8000")))
    p.add_argument("--camera", help="rpicam | v4l2 | test | none | auto (default: $MICROPLOTTER_CAMERA or auto)")
    p.add_argument("--data", help="where settings and the last design are kept (default: $MICROPLOTTER_DATA)")
    p.add_argument("--reload", action="store_true", help="restart when source files change (development)")
    args = p.parse_args(argv)

    if args.camera:
        os.environ["MICROPLOTTER_CAMERA"] = args.camera
    if args.data:
        os.environ["MICROPLOTTER_DATA"] = args.data
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    import uvicorn

    uvicorn.run("clientSide.web.server:create_app", factory=True, host=args.host, port=args.port,
                reload=args.reload, reload_dirs=[os.path.dirname(os.path.dirname(__file__))] if args.reload else None)
