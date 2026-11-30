"""Optional Raspberry Pi GPIO: a stop button and a status LED.

Uses ``gpiozero`` (installed with ``uv sync --extra pi``). Without it, or on a
computer without GPIO pins, the classes here do nothing, so the web server
can always import this module.

Pins are BCM numbers (``17`` is GPIO17, physical pin 11) taken from
``MICROPLOTTER_ESTOP_PIN`` and ``MICROPLOTTER_LED_PIN``. The button connects
the pin to ground (the internal pull-up is used); the LED needs a series
resistor of about 330 Ω.

The button is a convenience stop. An emergency stop must cut motor and piezo
power in hardware.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable

log = logging.getLogger(__name__)

try:
    import gpiozero
except Exception:  # not installed, or no GPIO hardware
    gpiozero = None


def available() -> bool:
    """True when gpiozero could be imported."""
    return gpiozero is not None


def _pin(name: str) -> int | None:
    """The pin number in an environment variable, or None."""
    value = os.environ.get(name, "").strip()
    return int(value) if value.isdigit() else None


class PanelIO:
    """The stop button and status LED, each optional.

    ``on_stop`` is called when the button is pressed. Pins default to the
    environment variables described in the module documentation.
    """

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
        except Exception as exc:
            log.warning("GPIO setup failed: %s", exc)

    def show_state(self, state: str) -> None:
        """Show a machine state: off when disconnected, on when idle, slow blink while moving, fast blink on alarm."""
        led = self._led
        if led is None or state == getattr(self, "_shown", None):
            return  # status arrives several times a second; restarting a blink would make it flicker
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
        """Release the pins."""
        for dev in (self._button, self._led):
            if dev is not None:
                dev.close()
