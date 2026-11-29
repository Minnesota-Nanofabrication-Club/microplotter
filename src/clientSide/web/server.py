"""FastAPI app: REST for actions, a WebSocket for live state, MJPEG for the camera.

All state (loaded design, plot settings, machine connection, running job) is
held here on the Pi, so every browser that opens the page — laptop over the
Ethernet cable, phone over Wi-Fi — sees and controls the same machine.

    GET  /                      the web UI (static/)
    WS   /ws                    snapshot on connect, then status/log/progress/job/design events
    GET  /api/state             same snapshot as the WebSocket's first message
    GET  /api/health            liveness check (used by the deploy hook)
    POST /api/design?name=x.svg raw SVG body → job
    GET  /api/job               current job (summary, warnings, groups, toolpaths)
    GET  /api/job.gcode         download the G-code
    PUT  /api/settings          PlotSettings fields (partial) → job
    GET  /api/profiles          machine profiles (profiles/*.toml)
    POST /api/profiles/{name}   load a profile into the settings → job
    GET  /api/ports             serial ports
    POST /api/connect           {"kind": "grbl", "port": "/dev/ttyUSB0", "baud": 115200}
                                {"kind": "duet", "host": "192.168.1.50", "password": ""}
    POST /api/disconnect
    POST /api/command           {"line": "$$"}
    POST /api/jog               {"dx": 1, "dy": 0, "feed": 500}
    POST /api/action/{name}     home | unlock | zero | origin | pause | resume | stop | jog_cancel
    POST /api/job/run           stream the current job to the machine
    GET  /camera/info
    GET  /camera/stream.mjpg
    GET  /camera/snapshot.jpg
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from clientSide.camera import Camera
from clientSide.gcode import PlotJob, PlotSettings, SvgDocument, build_job, flatten_tolerance, parse_svg
from clientSide.gcode.grbl import list_ports
from clientSide.machine import MachineError, MachineService
from clientSide.machine.gpio import PanelIO

log = logging.getLogger(__name__)

STATIC = Path(__file__).with_name("static")
REPO_PROFILES = Path(__file__).resolve().parents[3] / "profiles"
MAX_SVG_BYTES = 20 * 1024 * 1024


def default_data_dir() -> Path:
    return Path(os.environ.get("MICROPLOTTER_DATA", Path.home() / ".local/share/microplotter"))


def profiles_dir() -> Path:
    return Path(os.environ.get("MICROPLOTTER_PROFILES", REPO_PROFILES))


# ---------------------------------------------------------------- design state


class Design:
    """The loaded SVG, the plot settings and the job built from them."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.name: str | None = None
        self.svg: str | None = None
        self._docs: dict[float, SvgDocument] = {}
        self.settings = self._load_settings()
        self.job: PlotJob | None = None
        self.error: str | None = None
        self.all_groups: list[str] = []
        self._restore_design()

    # -- persistence
    @property
    def _settings_file(self) -> Path:
        return self.data_dir / "settings.json"

    def _load_settings(self) -> PlotSettings:
        try:
            return PlotSettings.from_dict(json.loads(self._settings_file.read_text()))
        except (OSError, ValueError, TypeError):
            prof = profiles_dir() / "microplotter.toml"
            try:
                return PlotSettings.from_toml(prof) if prof.exists() else PlotSettings()
            except (OSError, ValueError):
                return PlotSettings()

    def _save_settings(self) -> None:
        self._settings_file.write_text(json.dumps(self.settings.to_dict(), indent=2))

    def _restore_design(self) -> None:
        meta = self.data_dir / "design.json"
        try:
            name = json.loads(meta.read_text())["name"]
            svg = (self.data_dir / "design.svg").read_text(encoding="utf-8")
        except (OSError, ValueError, KeyError):
            return
        try:
            self.load(name, svg, persist=False)
        except ValueError:
            pass

    # -- operations
    def load(self, name: str, svg: str, *, persist: bool = True) -> None:
        doc = parse_svg(svg, self.settings.tolerance)  # raises SvgError (ValueError)
        with self._lock:
            self.name, self.svg = name, svg
            self._docs = {self.settings.tolerance: doc}
            self.settings.include = []
            self._rebuild()
        if persist:
            (self.data_dir / "design.svg").write_text(svg, encoding="utf-8")
            (self.data_dir / "design.json").write_text(json.dumps({"name": name}))

    def update_settings(self, changes: dict[str, Any]) -> None:
        merged = {**self.settings.to_dict(), **changes}
        new = PlotSettings.from_dict(merged)  # validates; raises ValueError
        with self._lock:
            if new.group_by != self.settings.group_by:
                new.include = []
            self.settings = new
            self._rebuild()
        self._save_settings()

    def _doc_for(self, s: PlotSettings) -> SvgDocument:
        def get(tol: float) -> SvgDocument:
            if tol not in self._docs:
                if len(self._docs) > 4:
                    self._docs.clear()
                self._docs[tol] = parse_svg(self.svg, tol)
            return self._docs[tol]

        doc = get(s.tolerance)
        tol = flatten_tolerance(doc, s)
        return get(tol) if tol < s.tolerance else doc

    def _rebuild(self) -> None:
        self.job, self.error = None, None
        if self.svg is None:
            return
        try:
            doc = self._doc_for(self.settings)
            self.all_groups = doc.group_keys(self.settings.group_by)
            inc = [g for g in self.settings.include if g in self.all_groups]
            self.settings.include = [] if set(inc) == set(self.all_groups) else inc
            self.job = build_job(doc, self.settings, source=self.name or "")
        except ValueError as exc:
            self.error = str(exc)

    def to_dict(self, *, toolpaths: bool = True) -> dict:
        s = self.settings
        out: dict[str, Any] = {
            "name": self.name,
            "settings": s.to_dict(),
            "bed": [s.bed_width, s.bed_height],
            "groups": self.all_groups,
            "error": self.error,
            "job": None,
        }
        job = self.job
        if job is not None:
            colors = {tp.group: tp.color for tp in job.toolpaths}
            out["job"] = {
                "summary": job.summary(),
                "warnings": job.warnings,
                "bounds": job.bounds,
                "lines": len(job.gcode),
                "paths": len(job.toolpaths),
                "draw_length": job.draw_length,
                "travel_length": job.travel_length,
                "estimated_seconds": job.estimated_seconds,
                "plotted_groups": job.groups,
                "colors": colors,
            }
            if toolpaths:
                index = {g: i for i, g in enumerate(job.groups)}
                out["job"]["toolpaths"] = [
                    {"g": index.get(tp.group, 0), "c": tp.color,
                     "p": [round(v, 4) for pt in tp.points for v in pt]}
                    for tp in job.toolpaths
                ]
        return out


# ---------------------------------------------------------------- the app


class Hub:
    """Fans machine/design events out to every connected WebSocket."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set[asyncio.Queue] = set()

    def publish(self, event: str, data: Any = None) -> None:
        """Thread-safe: callable from the machine worker thread."""
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        msg = {"type": event, "data": data}
        for q in list(self.clients):
            loop.call_soon_threadsafe(_offer, q, msg)


def _offer(q: asyncio.Queue, msg: dict) -> None:
    if q.full():  # a slow client: drop the oldest status update rather than block
        try:
            q.get_nowait()
        except asyncio.QueueEmpty:
            pass
    q.put_nowait(msg)


def create_app(
    *,
    service: MachineService | None = None,
    camera: Camera | None = None,
    data_dir: Path | None = None,
    gpio: bool = True,
) -> FastAPI:
    service = service or MachineService()
    camera = camera or Camera()
    design = Design(data_dir or default_data_dir())
    hub = Hub()
    panel: PanelIO | None = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal panel
        hub.loop = asyncio.get_running_loop()
        unsubscribe = service.subscribe(hub.publish)
        if gpio:
            panel = PanelIO(on_stop=service.hardware_stop)
            service.subscribe(lambda ev, data: panel.show_state(data["state"]) if ev == "status" else None)
        yield
        unsubscribe()
        camera.close()
        service.shutdown()
        if panel is not None:
            panel.close()

    app = FastAPI(title="Microplotter", lifespan=lifespan)
    app.state.service, app.state.camera, app.state.design = service, camera, design

    def machine_call(fn, *args, **kwargs) -> dict:
        try:
            fn(*args, **kwargs)
        except (MachineError, ValueError) as exc:
            raise HTTPException(409, str(exc)) from exc
        return {"ok": True}

    def design_changed() -> dict:
        hub.publish("design", {"name": design.name})
        return design.to_dict()

    def snapshot() -> dict:
        return {"machine": service.snapshot(), "camera": camera.info(), "design": design.to_dict(toolpaths=False)}

    # ------------------------------------------------------------ state
    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": _version()}

    @app.get("/api/state")
    def state() -> dict:
        return snapshot()

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        await socket.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        hub.clients.add(q)
        try:
            await socket.send_json({"type": "snapshot", "data": snapshot()})
            while True:
                await socket.send_json(await q.get())
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.clients.discard(q)

    # ------------------------------------------------------------ design
    @app.post("/api/design")
    async def upload_design(request: Request, name: str = "design.svg") -> dict:
        body = await request.body()
        if len(body) > MAX_SVG_BYTES:
            raise HTTPException(413, "SVG too large (20 MB max)")
        try:
            text = body.decode("utf-8-sig")
            await asyncio.to_thread(design.load, Path(name).name, text)
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(400, f"cannot open {name}: {exc}") from exc
        service.message(f"loaded design {design.name}")
        return design_changed()

    @app.get("/api/job")
    def get_job() -> dict:
        return design.to_dict()

    @app.get("/api/job.gcode")
    def get_gcode() -> Response:
        if design.job is None:
            raise HTTPException(404, "no job: load an SVG first")
        name = Path(design.name or "design").with_suffix(".gcode").name
        return PlainTextResponse(design.job.text(), headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.put("/api/settings")
    async def put_settings(changes: dict = Body(...)) -> dict:
        try:
            await asyncio.to_thread(design.update_settings, changes)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        return design_changed()

    @app.get("/api/profiles")
    def get_profiles() -> list[str]:
        d = profiles_dir()
        return sorted(p.stem for p in d.glob("*.toml")) if d.is_dir() else []

    @app.post("/api/profiles/{name}")
    async def load_profile(name: str) -> dict:
        path = profiles_dir() / f"{Path(name).name}.toml"
        if not path.is_file():
            raise HTTPException(404, f"no profile {name}")
        try:
            prof = PlotSettings.from_toml(path)
            await asyncio.to_thread(design.update_settings, prof.to_dict())
        except (OSError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        service.message(f"loaded profile {name}")
        return design_changed()

    # ----------------------------------------------------------- machine
    @app.get("/api/ports")
    def ports() -> list[dict]:
        found = [{"device": d, "description": desc} for d, desc in list_ports()]
        if Path("/dev/grbl").exists():
            found.insert(0, {"device": "/dev/grbl", "description": "GRBL board (udev symlink)"})
        found.append({"device": "sim", "description": "Simulator (no hardware)"})
        return found

    @app.post("/api/connect")
    def connect(params: dict = Body(...)) -> dict:
        params = dict(params)
        kind = params.pop("kind", "grbl")
        if kind == "grbl" and not params.get("port"):
            raise HTTPException(400, "choose a serial port")
        if kind == "duet" and not params.get("host"):
            raise HTTPException(400, "enter the Duet's IP address or hostname")
        allowed = {"grbl": {"port", "baud"}, "duet": {"host", "password"}}.get(kind)
        if allowed is None:
            raise HTTPException(400, f"unknown controller kind {kind!r}")
        return machine_call(service.connect, kind, **{k: v for k, v in params.items() if k in allowed})

    @app.post("/api/disconnect")
    def disconnect() -> dict:
        return machine_call(service.disconnect)

    @app.post("/api/command")
    def command(body: dict = Body(...)) -> dict:
        line = str(body.get("line", "")).strip()
        if not line:
            raise HTTPException(400, "empty command")
        return machine_call(service.command, line)

    @app.post("/api/jog")
    def jog(body: dict = Body(...)) -> dict:
        try:
            dx, dy, feed = float(body.get("dx", 0)), float(body.get("dy", 0)), float(body.get("feed", 500))
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, "dx, dy and feed must be numbers") from exc
        if feed <= 0:
            raise HTTPException(400, "feed must be positive")
        return machine_call(service.jog, dx, dy, feed)

    @app.post("/api/action/{name}")
    def action(name: str) -> dict:
        return machine_call(service.action, name)

    @app.post("/api/job/run")
    def run_job() -> dict:
        if design.job is None or not design.job.toolpaths:
            raise HTTPException(409, "nothing to plot: load an SVG first")
        return machine_call(service.run_job, list(design.job.gcode), design.name or "design")

    # ------------------------------------------------------------ camera
    @app.get("/camera/info")
    def camera_info() -> dict:
        return camera.info()

    @app.get("/camera/stream.mjpg")
    async def camera_stream() -> StreamingResponse:
        if not camera.enabled:
            raise HTTPException(404, "camera disabled")

        async def body():
            async for frame in camera.frames():
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n")

        return StreamingResponse(body(), media_type="multipart/x-mixed-replace; boundary=frame",
                                 headers={"Cache-Control": "no-store"})

    @app.get("/camera/snapshot.jpg")
    async def camera_snapshot() -> Response:
        frame = await camera.snapshot() if camera.enabled else None
        if frame is None:
            raise HTTPException(503, camera.error or "no camera frame")
        return Response(frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------ static
    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    @app.middleware("http")
    async def revalidate_static(request: Request, call_next):
        # Browsers must re-check (cheap ETag hit) so a deploy shows up on the next reload.
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def _version() -> str:
    rev = os.environ.get("MICROPLOTTER_REVISION")
    if rev:
        return rev
    stamp = Path(__file__).resolve().parents[3] / "REVISION"  # written by the deploy hook
    if stamp.is_file():
        return stamp.read_text().strip()
    try:
        from importlib.metadata import version

        return version("microplotter")
    except Exception:
        return "dev"
