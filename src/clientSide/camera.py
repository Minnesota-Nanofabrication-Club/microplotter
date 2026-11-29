"""Live camera as an MJPEG stream, from a subprocess that writes JPEGs to stdout.

Sources (``MICROPLOTTER_CAMERA`` or ``--camera``):

``rpicam``  Pi camera on the CSI port via ``rpicam-vid`` (``libcamera-vid`` on
            older images). No Python camera bindings needed, so the app's
            Python version is independent of the OS's ``python3-picamera2``.
``v4l2``    A USB webcam (``/dev/video0``) through ffmpeg; handy on a laptop.
``test``    ffmpeg's moving test pattern; no camera needed.
``none``    Camera disabled.
``auto``    rpicam if installed, else none (the default).

The capture process starts when the first viewer connects and stops a few
seconds after the last one leaves, so an idle Pi isn't encoding video.
MJPEG is plain HTTP (``<img src="/camera/stream.mjpg">``), works in every
browser, and on a direct Ethernet link the latency is well under 200 ms.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import threading
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

log = logging.getLogger(__name__)

SOI, EOI = b"\xff\xd8", b"\xff\xd9"
IDLE_STOP_SECONDS = 5.0


@dataclass
class CameraConfig:
    source: str = "auto"
    width: int = 1280
    height: int = 720
    fps: int = 20
    quality: int = 80  # JPEG quality 1-100
    device: str = "/dev/video0"  # v4l2 only
    extra: str = ""  # extra args for rpicam-vid, e.g. "--hflip --vflip --rotation 180"

    @classmethod
    def from_env(cls) -> CameraConfig:
        env = os.environ.get
        return cls(
            source=env("MICROPLOTTER_CAMERA", "auto"),
            width=int(env("MICROPLOTTER_CAMERA_WIDTH", "1280")),
            height=int(env("MICROPLOTTER_CAMERA_HEIGHT", "720")),
            fps=int(env("MICROPLOTTER_CAMERA_FPS", "20")),
            quality=int(env("MICROPLOTTER_CAMERA_QUALITY", "80")),
            device=env("MICROPLOTTER_CAMERA_DEVICE", "/dev/video0"),
            extra=env("MICROPLOTTER_CAMERA_ARGS", ""),
        )


def resolve_source(source: str) -> str:
    if source != "auto":
        return source
    return "rpicam" if (shutil.which("rpicam-vid") or shutil.which("libcamera-vid")) else "none"


def capture_command(cfg: CameraConfig) -> list[str] | None:
    src = resolve_source(cfg.source)
    w, h, fps = str(cfg.width), str(cfg.height), str(cfg.fps)
    ffq = str(max(2, min(31, round(31 - cfg.quality * 0.29))))  # ffmpeg -q:v: 2 best … 31 worst
    if src == "rpicam":
        exe = shutil.which("rpicam-vid") or shutil.which("libcamera-vid") or "rpicam-vid"
        return [exe, "-t", "0", "-n", "--codec", "mjpeg", "--width", w, "--height", h,
                "--framerate", fps, "-q", str(cfg.quality), *cfg.extra.split(), "-o", "-"]
    if src == "v4l2":
        return ["ffmpeg", "-loglevel", "error", "-f", "v4l2", "-framerate", fps, "-video_size", f"{w}x{h}",
                "-i", cfg.device, "-f", "mjpeg", "-q:v", ffq, "-"]
    if src == "test":
        return ["ffmpeg", "-loglevel", "error", "-re", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate={fps}",
                "-f", "mjpeg", "-q:v", ffq, "-"]
    return None


def split_jpegs(buffer: bytearray) -> list[bytes]:
    """Pop complete JPEG frames off the front of ``buffer``."""
    frames = []
    while True:
        start = buffer.find(SOI)
        if start < 0:
            buffer.clear()
            return frames
        end = buffer.find(EOI, start + 2)
        if end < 0:
            del buffer[:start]
            return frames
        frames.append(bytes(buffer[start:end + 2]))
        del buffer[:end + 2]


class Camera:
    def __init__(self, cfg: CameraConfig | None = None) -> None:
        self.cfg = cfg or CameraConfig.from_env()
        self.source = resolve_source(self.cfg.source)
        self.frame: bytes | None = None
        self.frame_time = 0.0
        self.error = ""
        self._seq = 0
        self._viewers = 0
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._cond = threading.Condition()
        self._stop_timer: threading.Timer | None = None

    @property
    def enabled(self) -> bool:
        return capture_command(self.cfg) is not None

    def info(self) -> dict:
        return {
            "enabled": self.enabled,
            "source": self.source,
            "width": self.cfg.width,
            "height": self.cfg.height,
            "fps": self.cfg.fps,
            "running": self._proc is not None and self._proc.poll() is None,
            "error": self.error,
        }

    # ------------------------------------------------------------ process
    def _start(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            cmd = capture_command(self.cfg)
            if cmd is None:
                self.error = "camera disabled"
                return
            log.info("starting camera: %s", " ".join(cmd))
            try:
                self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            except OSError as exc:
                self.error = f"cannot start {cmd[0]}: {exc}"
                log.error(self.error)
                return
            self.error = ""
            threading.Thread(target=self._reader, args=(self._proc,), daemon=True, name="camera").start()

    def _reader(self, proc: subprocess.Popen) -> None:
        buf = bytearray()
        assert proc.stdout is not None
        while True:
            chunk = proc.stdout.read(65536)
            if not chunk:
                break
            buf += chunk
            frames = split_jpegs(buf)
            if frames:
                with self._cond:
                    self.frame = frames[-1]
                    self.frame_time = time.time()
                    self._seq += 1
                    self._cond.notify_all()
        code = proc.wait()
        if code not in (0, -15, None) and proc is self._proc:
            err = (proc.stderr.read() if proc.stderr else b"").decode(errors="replace").strip()
            self.error = f"camera exited ({code}): {err[-300:]}"
            log.error(self.error)
        with self._cond:
            self._cond.notify_all()

    def _stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            log.info("stopping camera (no viewers)")
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()

    def _acquire(self) -> None:
        with self._lock:
            self._viewers += 1
            if self._stop_timer is not None:
                self._stop_timer.cancel()
                self._stop_timer = None
        self._start()

    def _release(self) -> None:
        with self._lock:
            self._viewers -= 1
            if self._viewers <= 0:
                self._viewers = 0
                self._stop_timer = threading.Timer(IDLE_STOP_SECONDS, self._stop)
                self._stop_timer.daemon = True
                self._stop_timer.start()

    def _wait_frame(self, after: int, timeout: float) -> tuple[int, bytes | None]:
        with self._cond:
            self._cond.wait_for(lambda: self._seq != after or self._proc is None, timeout)
            return self._seq, self.frame

    # --------------------------------------------------------------- API
    async def frames(self) -> AsyncIterator[bytes]:
        """Yield each new JPEG frame as long as the caller keeps iterating."""
        self._acquire()
        try:
            seq = -1
            while True:
                new_seq, frame = await asyncio.to_thread(self._wait_frame, seq, 2.0)
                if self.error:  # capture process failed or exited
                    return
                if new_seq != seq and frame is not None:
                    seq = new_seq
                    yield frame
        finally:
            self._release()

    async def snapshot(self, timeout: float = 5.0) -> bytes | None:
        """Latest frame, starting the camera briefly if nobody is watching."""
        if self.frame is not None and time.time() - self.frame_time < 1.0:
            return self.frame
        self._acquire()
        try:
            deadline = time.monotonic() + timeout
            seq = self._seq
            while time.monotonic() < deadline:
                new_seq, frame = await asyncio.to_thread(self._wait_frame, seq, 0.5)
                if new_seq != seq and frame is not None:
                    return frame
                if self.error:
                    return None
            return None
        finally:
            self._release()

    def close(self) -> None:
        if self._stop_timer is not None:
            self._stop_timer.cancel()
        self._stop()
