"""A small Python client for the web service, for scripts and experiments.

    from clientSide.client import Microplotter

    plotter = Microplotter("http://microplotter.local")
    plotter.connect("/dev/grbl")
    plotter.home()
    plotter.move(x=10, y=10, z=0)
    plotter.piezo_connect("/dev/piezo")
    plotter.piezo_set(frequency=440_000, amplitude=5, mode="direct")
    plotter.piezo_pulse(50)
    plotter.set_offset(2.0, 1.5)       # design origin 2 mm right of and 1.5 mm above the marker
    plotter.zero_at_marker()           # with the tip on the marker

Every method sends one request to the HTTP API (``docs/src/web-api.md``) and
raises :class:`ApiError` with the server's message if it fails. Only the
standard library is used, so the module can be copied to any computer.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request


class ApiError(RuntimeError):
    """The server returned an error."""


class Microplotter:
    """The web service at ``url``."""

    def __init__(self, url: str = "http://microplotter.local", timeout: float = 10.0) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout

    def request(self, method: str, path: str, data: dict | None = None) -> dict:
        """Send a request to ``/api<path>`` and return the decoded JSON reply."""
        payload = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(f"{self.url}/api{path}", data=payload, method=method,
                                     headers={"Content-Type": "application/json"} if payload else {})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            try:
                message = json.loads(exc.read()).get("error", str(exc))
            except ValueError:
                message = str(exc)
            raise ApiError(message) from None

    def state(self) -> dict:
        """Machine state (``state()["machine"]["status"]`` has the position)."""
        return self.request("GET", "/state")

    def position(self) -> list[float] | None:
        """Work position [x, y, z] in mm, or None when unknown."""
        status = self.state()["machine"]["status"]
        return status["wpos"] or status["mpos"]

    def wait_idle(self, timeout: float = 120.0) -> None:
        """Wait until the machine is connected, not busy and idle."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            machine = self.state()["machine"]
            if machine["connected"] and not machine["busy"] and machine["status"]["state"] == "idle":
                return
            time.sleep(0.2)
        raise ApiError("timed out waiting for the machine to become idle")

    def connect(self, port: str = "/dev/grbl", baud: int = 115200) -> None:
        """Connect to the GRBL board and wait until it is ready."""
        self.request("POST", "/motion/connect", {"kind": "grbl", "port": port, "baud": baud})
        self.wait_idle(15)

    def disconnect(self) -> None:
        """Close the machine connection."""
        self.request("POST", "/motion/disconnect")

    def command(self, line: str) -> None:
        """Send one G-code line or ``$`` command."""
        self.request("POST", "/motion/command", {"line": line})

    def home(self) -> None:
        """Run the homing cycle and wait for it to finish."""
        self.request("POST", "/motion/home")
        self.wait_idle()

    def unlock(self) -> None:
        """Clear an alarm without homing."""
        self.request("POST", "/motion/unlock")

    def move(self, x: float | None = None, y: float | None = None, z: float | None = None,
             feed: float = 500.0, wait: bool = True) -> None:
        """Move to a work position (mm); omitted axes stay where they are."""
        self.request("POST", "/motion/move", {"x": x, "y": y, "z": z, "feed": feed})
        if wait:
            self.wait_idle()

    def jog(self, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0, feed: float = 500.0, wait: bool = True) -> None:
        """Move relative to the current position (mm)."""
        self.request("POST", "/motion/jog", {"dx": dx, "dy": dy, "dz": dz, "feed": feed})
        if wait:
            self.wait_idle()

    def zero(self, axes: str = "xy") -> None:
        """Make the current position work zero on ``axes``."""
        self.request("POST", "/motion/zero", {"axes": axes})

    def stop(self) -> None:
        """Stop the job or reset the motion board, and switch the piezo output off."""
        self.request("POST", "/stop")

    def set_offset(self, offset_x: float | None = None, offset_y: float | None = None) -> dict:
        """Set the start offset (mm) from the alignment marker to the work zero; returns the alignment."""
        return self.request("PUT", "/alignment", {"offset_x": offset_x, "offset_y": offset_y})

    def zero_at_marker(self) -> dict:
        """The tip is on the alignment marker: make marker + start offset the work zero."""
        position = self.request("POST", "/alignment/zero")
        self.wait_idle(15)
        return position

    def run(self, gcode: str, name: str = "script.gcode") -> None:
        """Load G-code as the program and start it."""
        self.request_text("POST", f"/design?name={name}", gcode)
        self.request("POST", "/job")

    def request_text(self, method: str, path: str, text: str) -> dict:
        """Send a plain-text body (a program or SVG) and return the JSON reply."""
        req = urllib.request.Request(f"{self.url}/api{path}", data=text.encode(), method=method,
                                     headers={"Content-Type": "text/plain"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            raise ApiError(json.loads(exc.read()).get("error", str(exc))) from None

    def piezo_connect(self, port: str = "/dev/piezo") -> dict:
        """Connect to the piezo board; returns its state."""
        return self.request("POST", "/piezo/connect", {"port": port})

    def piezo_on(self) -> None:
        """Request piezo output (in external mode: allow the trigger to switch it)."""
        self.request("POST", "/piezo/on")

    def piezo_off(self) -> None:
        """Stop the piezo output."""
        self.request("POST", "/piezo/off")

    def piezo_pulse(self, ms: float) -> None:
        """Request piezo output for ``ms`` whole milliseconds."""
        self.request("POST", "/piezo/pulse", {"ms": ms})

    def piezo_set(self, frequency: float | None = None, amplitude: float | None = None,
                  mode: str | None = None) -> dict:
        """Set frequency (Hz), amplitude (%) and/or mode (direct, loopback, external); returns the new state."""
        return self.request("PUT", "/piezo", {"frequency": frequency, "amplitude": amplitude, "mode": mode})

    def piezo_disconnect(self) -> None:
        """Stop the piezo output and disconnect the board."""
        self.request("POST", "/piezo/disconnect")

    def piezo_state(self) -> dict:
        """The piezo board's connection and output state."""
        return self.request("GET", "/piezo")

    def piezo_command(self, line: str) -> str:
        """Send a raw firmware command; returns the reply line."""
        return self.request("POST", "/piezo/command", {"line": line})["reply"]
