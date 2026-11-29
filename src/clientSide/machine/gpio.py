"""Optional Raspberry Pi GPIO: a physical stop button and a status light.

Uses ``gpiozero`` (``uv sync --extra pi``), which on a Pi 4 running Raspberry
Pi OS Bookworm/Trixie talks to the pins through ``lgpio``. Everything here is
a no-op when gpiozero is missing (e.g. on your laptop), so the server can
always import this module.

Pins are BCM numbers (``GPIO17`` = physical pin 11). Configure with env vars
in the systemd unit, e.g. ``MICROPLOTTER_ESTOP_PIN=17`` and
``MICROPLOTTER_LED_PIN=27``. The stop button is wired between the pin and
GND (the internal pull-up is enabled); the LED through a ~330 Ω resistor.

This is a convenience stop, not a safety-rated E-stop: a real E-stop should
cut motor/piezo power in hardware.

GRBL itself is reached over USB serial (or the Pi UART on GPIO 14/15 as
``/dev/serial0``) via pyserial, see :mod:`clientSide.machine.grbl`.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

log = logging.getLogger(__name__)

try:  # pragma: no cover - only on a Pi with the extra installed
    import gpiozero
except Exception:  # ImportError, or no pin factory available
    gpiozero = None


def available() -> bool:
    return gpiozero is not None


def _pin(name: str) -> int | None:
    value = os.environ.get(name, "").strip()
    return int(value) if value.isdigit() else None


class PanelIO:
    """Stop button + status LED, both optional."""

    def __init__(self, on_stop: Callable[[], None], estop_pin: int | None = None, led_pin: int | None = None) -> None:
        estop_pin = estop_pin if estop_pin is not None else _pin("MICROPLOTTER_ESTOP_PIN")
        led_pin = led_pin if led_pin is not None else _pin("MICROPLOTTER_LED_PIN")
        self._button = self._led = None
        if (estop_pin is None and led_pin is None) or gpiozero is None:
            if estop_pin is not None or led_pin is not None:
                log.warning("GPIO pins configured but gpiozero is not installed (uv sync --extra pi)")
            return
        try:
            if estop_pin is not None:
                self._button = gpiozero.Button(estop_pin, pull_up=True, bounce_time=0.05)
                self._button.when_pressed = on_stop
                log.info("stop button on GPIO%d", estop_pin)
            if led_pin is not None:
                self._led = gpiozero.LED(led_pin)
                log.info("status LED on GPIO%d", led_pin)
        except Exception as exc:  # pragma: no cover
            log.warning("GPIO setup failed: %s", exc)

    def show_state(self, state: str) -> None:
        """Off = disconnected, on = idle, blinking = running, fast blink = alarm."""
        led = self._led
        if led is None or state == getattr(self, "_shown", None):
            return  # don't restart a blink 4× a second
        self._shown = state
        if state == "disconnected":
            led.off()
        elif state in ("run", "jog", "home"):
            led.blink(on_time=0.5, off_time=0.5)
        elif state in ("alarm", "door"):
            led.blink(on_time=0.1, off_time=0.1)
        else:
            led.on()

    def close(self) -> None:
        for dev in (self._button, self._led):
            if dev is not None:
                dev.close()
