"""HTTP routes for the hardware: the motion board, the piezo board, alignment and stop.

The blueprint ``hardware_api`` is registered under ``/api`` by
:func:`clientSide.web.create_app` and uses the :class:`~backend.hardware.Hardware`
stored in ``app.extensions["hardware"]``. Every route is a thin wrapper: it
validates the request, calls one :class:`Hardware` method and returns JSON.
Errors are ``{"error": "message"}`` with status 400 (bad request) or 409 (the
board refused, is busy or is not connected).

============================  ===================================================
Route                         Action
============================  ===================================================
``GET  /api/hardware``        Both boards and the alignment in one object
``POST /api/stop``            Stop motion and switch the piezo off
                              (``{"immediate": true}``: soft reset at once)
``GET  /api/motion``          Motion board connection, state, position and job
``GET  /api/motion/ports``    Serial ports (``/dev/grbl``, ``/dev/piezo``, ``sim``)
``POST /api/motion/...``      ``connect``, ``disconnect``, ``command``, ``jog``,
                              ``move``, ``zero``, ``position`` and the actions
                              ``home``, ``unlock``, ``pause``, ``resume``,
                              ``stop``, ``reset``, ``jog_cancel``, ``origin``
``GET  /api/piezo``           Piezo board connection and output state
``PUT  /api/piezo``           Frequency, amplitude and trigger mode
``POST /api/piezo/...``       ``connect``, ``disconnect``, ``on``, ``off``,
                              ``pulse``, ``command``
``GET|PUT /api/alignment``    The start offset from the alignment marker
``POST /api/alignment/...``   ``zero`` (tip on the marker: set the work zero),
                              ``goto`` (move back to the marker)
============================  ===================================================

The motion routes also answer at their original, un-prefixed paths
(``/api/connect``, ``/api/jog``, ``/api/action/<name>`` …) so existing scripts
keep working.
"""

from __future__ import annotations

from flask import Blueprint, Response, current_app, jsonify, request

from backend.hardware import Hardware, HardwareError

hardware_api = Blueprint("hardware", __name__)

DEFAULT_FEED = 500.0
MOTION_ACTIONS = ("home", "unlock", "pause", "resume", "stop", "reset", "jog_cancel", "origin")


def hardware() -> Hardware:
    """The application's :class:`Hardware`."""
    return current_app.extensions["hardware"]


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
    if isinstance(value, bool):
        raise ValueError(f"{key} must be a number")
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a number") from None


def call(fn, *args, **kwargs):
    """Call a hardware operation, turning its errors into 409 responses and ``None`` into ``{"ok": true}``."""
    try:
        result = fn(*args, **kwargs)
    except (*HardwareError, ValueError) as exc:
        return error(str(exc), 409)
    return jsonify(result if isinstance(result, (dict, list)) else {"ok": True})


def feed_from(data: dict) -> float:
    """The ``feed`` field (mm/min, default 500); raises ``ValueError`` unless positive."""
    feed = number(data, "feed", DEFAULT_FEED)
    if feed <= 0:
        raise ValueError("feed must be positive")
    return feed


# ----------------------------------------------------------------------------- both boards


@hardware_api.get("/hardware")
def hardware_state():
    """Motion board, piezo board and alignment."""
    return jsonify(hardware().snapshot())


@hardware_api.post("/stop")
def stop_everything():
    """Stop the job (or reset the motion board) and switch the piezo output off.

    ``{"immediate": true}`` soft-resets the motion board at once instead of decelerating first.
    """
    hw = hardware()
    return call(hw.emergency_stop if body().get("immediate") is True else hw.stop)


# ----------------------------------------------------------------------------- motion board


@hardware_api.get("/motion")
def motion_state():
    """Connection, state, position and job progress of the motion board."""
    return jsonify(hardware().motion.snapshot())


@hardware_api.get("/motion/ports")
@hardware_api.get("/ports")
def ports():
    """Serial ports on the Pi, with the udev aliases and the simulator."""
    return jsonify(Hardware.ports())


@hardware_api.post("/motion/connect")
@hardware_api.post("/connect")
def connect():
    """Connect: ``{"kind": "grbl", "port", "baud"}`` or ``{"kind": "duet", "host", "password"}``."""
    data = body()
    kind = data.get("kind", "grbl")
    motion = hardware().motion
    if kind == "grbl":
        if not data.get("port"):
            return error("Choose a serial port first")
        try:
            baud = int(data.get("baud", 115200))
        except (TypeError, ValueError):
            return error("Baud rate must be a number")
        return call(motion.connect, "grbl", port=str(data["port"]), baud=baud)
    if kind == "duet":
        if not data.get("host"):
            return error("Enter the Duet's address first")
        return call(motion.connect, "duet", host=str(data["host"]), password=str(data.get("password", "")))
    return error(f"Unknown board type {kind!r}")


@hardware_api.post("/motion/disconnect")
@hardware_api.post("/disconnect")
def disconnect():
    """Close the motion board connection."""
    return call(hardware().motion.disconnect)


@hardware_api.post("/motion/command")
@hardware_api.post("/command")
def command():
    """Send one G-code line or ``$`` command: ``{"line"}``."""
    line = str(body().get("line", "")).strip()
    if not line:
        return error("Empty command")
    return call(hardware().motion.command, line)


@hardware_api.post("/motion/jog")
@hardware_api.post("/jog")
def jog():
    """Relative move: ``{"dx", "dy", "dz", "feed"}`` in mm and mm/min; omitted axes do not move."""
    data = body()
    try:
        dx, dy, dz = (number(data, key, 0.0) for key in ("dx", "dy", "dz"))
        feed = feed_from(data)
    except ValueError as exc:
        return error(str(exc))
    return call(hardware().motion.jog, dx, dy, dz, feed)


@hardware_api.post("/motion/move")
@hardware_api.post("/move")
def move():
    """Absolute move in work coordinates: ``{"x", "y", "z", "feed"}``; omitted axes do not move."""
    data = body()
    try:
        x, y, z = (number(data, key) for key in ("x", "y", "z"))
        feed = feed_from(data)
    except ValueError as exc:
        return error(str(exc))
    if x is None and y is None and z is None:
        return error("give at least one of x, y, z")
    return call(hardware().motion.move_to, x, y, z, feed)


@hardware_api.post("/motion/zero")
@hardware_api.post("/zero")
def zero():
    """Make the current position work zero: ``{"axes": "xyz"}`` (default ``"xy"``)."""
    return call(hardware().motion.set_zero, str(body().get("axes", "xy")))


@hardware_api.post("/motion/position")
def set_position():
    """Give the current position work coordinates: ``{"x", "y", "z"}``; omitted axes keep their offset."""
    data = body()
    try:
        x, y, z = (number(data, key) for key in ("x", "y", "z"))
    except ValueError as exc:
        return error(str(exc))
    return call(hardware().motion.set_position, x, y, z)


@hardware_api.post("/motion/<name>")
@hardware_api.post("/action/<name>")
def motion_action(name: str):
    """A named action: home, unlock, pause, resume, stop, reset, jog_cancel or origin."""
    if name not in MOTION_ACTIONS:
        return error(f"unknown action {name!r}", 404)
    return call(hardware().motion.action, name)


# ----------------------------------------------------------------------------- piezo board


@hardware_api.get("/piezo")
def piezo_state():
    """Piezo board connection and state."""
    return jsonify(hardware().piezo.snapshot())


@hardware_api.post("/piezo/connect")
def piezo_connect():
    """Connect to the piezo board: ``{"port"}`` (``/dev/piezo``, or ``sim``); returns its state."""
    port = str(body().get("port", "")).strip()
    if not port:
        return error("Choose the piezo board's port first")
    piezo = hardware().piezo
    return call(lambda: (piezo.connect(port), piezo.snapshot())[1])


@hardware_api.post("/piezo/disconnect")
def piezo_disconnect():
    """Stop the output and disconnect the piezo board."""
    return call(hardware().piezo.disconnect)


@hardware_api.post("/piezo/on")
def piezo_on():
    """Switch the piezo output on (in external mode: let the trigger input switch it)."""
    return call(hardware().piezo.on)


@hardware_api.post("/piezo/off")
def piezo_off():
    """Switch the piezo output off."""
    return call(hardware().piezo.off)


@hardware_api.post("/piezo/pulse")
def piezo_pulse():
    """Request output for ``{"ms"}`` whole milliseconds (1 to 60000)."""
    try:
        ms = number(body(), "ms")
    except ValueError as exc:
        return error(str(exc))
    if ms is None:
        return error("give the pulse length in ms")
    return call(hardware().piezo.pulse, ms)


@hardware_api.put("/piezo")
def piezo_configure():
    """Set any of ``{"frequency", "amplitude", "mode"}`` (Hz, %, ``direct``/``loopback``/``external``)."""
    data = body()
    try:
        frequency, amplitude = number(data, "frequency"), number(data, "amplitude")
    except ValueError as exc:
        return error(str(exc))
    piezo = hardware().piezo
    return call(lambda: (piezo.configure(frequency, amplitude, data.get("mode")), piezo.snapshot())[1])


@hardware_api.post("/piezo/command")
def piezo_command():
    """Send a raw firmware command: ``{"line"}``; returns ``{"reply"}``."""
    line = str(body().get("line", "")).strip()
    if not line:
        return error("Empty command")
    return call(lambda: {"reply": hardware().piezo.command(line)})


# ----------------------------------------------------------------------------- alignment


@hardware_api.get("/alignment")
def alignment_state():
    """The start offset and the marker's position in work coordinates."""
    return jsonify(hardware().alignment.to_dict())


@hardware_api.put("/alignment")
def alignment_set():
    """Change the start offset: ``{"offset_x", "offset_y"}`` in mm (either may be omitted)."""
    data = body()
    alignment = hardware().alignment
    try:
        alignment.set(number(data, "offset_x"), number(data, "offset_y"))
    except ValueError as exc:
        return error(str(exc))
    return jsonify(alignment.to_dict())


@hardware_api.post("/alignment/zero")
def alignment_zero():
    """The tip is on the marker: make marker + start offset the work zero. Returns the position assigned."""
    return call(hardware().zero_at_marker)


@hardware_api.post("/alignment/goto")
def alignment_goto():
    """Move the tip to the marker (``{"feed"}`` optional) to check the alignment."""
    try:
        feed = feed_from(body())
    except ValueError as exc:
        return error(str(exc))
    return call(hardware().goto_marker, feed)
