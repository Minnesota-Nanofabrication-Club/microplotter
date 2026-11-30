"""AD9833 sine generator, MCP4921 amplitude DAC and amplifier/trigger control of the Piezo Rev C board.

Runs under MicroPython on the RP2040. :meth:`PiezoController.service` is
called from the foreground loop in ``main.py``, so triggers and pulse ends
are handled with software latency (about 1 ms plus interpreter work).
"""

from machine import Pin, SPI
from time import ticks_ms, ticks_add, ticks_diff, sleep_us

import config


class PiezoController:
    """The waveform, amplitude and amplifier enable of the board.

    ``mode`` decides what switches the amplifier once a run is requested:
    ``direct`` (the request alone), ``loopback`` (GP16 drives J5 and the
    trigger input must read it back) or ``external`` (a switch or another
    controller drives J5). The amplifier is enabled only after the DAC has
    settled at the requested amplitude.
    """

    def __init__(self):
        # Disable the amplifier before configuring SPI or issuing commands.
        self.enable = Pin(config.ENABLE_GPIO, Pin.OUT, value=0)
        self.switch = Pin(config.TRIGGER_OUTPUT_GPIO, Pin.IN)
        self.trigger = Pin(config.TRIGGER_INPUT_GPIO, Pin.IN, Pin.PULL_DOWN)
        self.dds_cs = Pin(config.DDS_CS_GPIO, Pin.OUT, value=1)
        self.dac_cs = Pin(config.DAC_CS_GPIO, Pin.OUT, value=1)
        self.spi = SPI(
            0, baudrate=config.SPI_BAUDRATE_HZ, polarity=0, phase=0,
            bits=8, firstbit=SPI.MSB, sck=Pin(config.SCK_GPIO),
            mosi=Pin(config.MOSI_GPIO), miso=Pin(config.UNCONNECTED_MISO_GPIO),
        )
        self.mode = "direct"
        self.requested = False
        self.enabled = False
        self.fault = None
        self.amplitude_percent = 0.0
        self.target_code = 0
        self.applied_code = 0
        self.frequency_hz = 0
        self.frequency_word = 0
        self._settle_started = None
        self._request_started = None
        self._pulse_ms = None
        self._pulse_deadline = None

        self._write_dac(0)
        self.set_frequency(config.START_FREQUENCY_HZ)
        self.set_amplitude(config.START_AMPLITUDE_PERCENT)
        self.set_mode(config.DEFAULT_MODE)

    def _write_word(self, chip_select, word, polarity):
        """Send a 16-bit word to one chip, with both chips deselected while the clock mode changes."""
        self.dds_cs.value(1)
        self.dac_cs.value(1)
        self.spi.init(
            baudrate=config.SPI_BAUDRATE_HZ, polarity=polarity, phase=0,
            bits=8, firstbit=SPI.MSB, sck=Pin(config.SCK_GPIO),
            mosi=Pin(config.MOSI_GPIO), miso=Pin(config.UNCONNECTED_MISO_GPIO),
        )
        sleep_us(2)
        chip_select.value(0)
        try:
            self.spi.write(bytes((word >> 8, word & 0xFF)))
            sleep_us(2)
        finally:
            chip_select.value(1)
        sleep_us(2)

    def _write_dds(self, word):
        """Write an AD9833 register (SPI mode 2: clock idles high, data sampled on the falling edge)."""
        self._write_word(self.dds_cs, word, 1)

    def _write_dac(self, code):
        """Set the MCP4921 output code (SPI mode 0; unbuffered VREF, gain 1, output active).

        BUF must be 0 because VREF is connected to the 3.3 V rail.
        """
        self._write_word(self.dac_cs, 0x3000 | code, 0)
        self.applied_code = code

    def _blank(self):
        """Disable the amplifier and zero the DAC, keeping the run request."""
        self.enable.value(0)
        self.enabled = False
        self._settle_started = None
        self._write_dac(0)

    def stop(self):
        """Stop immediately at the GPIO, then command zero amplitude."""
        self.enable.value(0)
        self.enabled = False
        self.requested = False
        self._settle_started = None
        self._request_started = None
        self._pulse_ms = None
        self._pulse_deadline = None
        if self.mode == "loopback":
            self.switch.value(0)
        self._write_dac(0)

    def set_frequency(self, frequency_hz):
        """Set the sine frequency in Hz; the output is blanked while the DDS is reloaded."""
        frequency_hz = float(frequency_hz)
        if not (config.MIN_FREQUENCY_HZ <= frequency_hz <= config.MAX_FREQUENCY_HZ):
            raise ValueError("frequency must be between %d and %d Hz" % (
                config.MIN_FREQUENCY_HZ, config.MAX_FREQUENCY_HZ))
        word = int(frequency_hz * (1 << 28) / config.DDS_MCLK_HZ + 0.5)
        self._blank()
        # B28 and RESET set; load both FREQ0 halves and PHASE0, then leave reset with a sine output.
        self._write_dds(0x2100)
        self._write_dds(0x4000 | (word & 0x3FFF))
        self._write_dds(0x4000 | ((word >> 14) & 0x3FFF))
        self._write_dds(0xC000)
        self._write_dds(0x2000)
        self.frequency_hz = frequency_hz
        self.frequency_word = word

    def set_amplitude(self, percent):
        """Set the amplitude in percent of the DAC range; 0 stops the output."""
        percent = float(percent)
        if not (0.0 <= percent <= 100.0):
            raise ValueError("amplitude must be between 0 and 100 percent")
        code = int(percent * 4095 / 100 + 0.5)
        if code == 0:
            self.stop()
        else:
            self._blank()
        self.amplitude_percent = percent
        self.target_code = code

    def set_mode(self, mode):
        """Select ``loopback``, ``direct`` or ``external`` triggering; this stops the output."""
        if mode not in ("loopback", "direct", "external"):
            raise ValueError("mode must be loopback, direct, or external")
        self.stop()
        if mode == "loopback":
            self.switch.init(Pin.OUT, value=0)
        else:
            # GP16 is released so that a switch or another controller can drive J5.
            self.switch.init(Pin.IN, pull=None)
        self.mode = mode
        self.fault = None

    def start(self, pulse_ms=None):
        """Request output, continuously or for ``pulse_ms`` milliseconds (timed from the amplifier enable)."""
        if self.target_code == 0:
            raise ValueError("set a nonzero amplitude first, for example: amp 5")
        if pulse_ms is not None:
            if type(pulse_ms) is not int or not (1 <= pulse_ms <= config.MAX_PULSE_MS):
                raise ValueError("pulse duration must be 1..%d ms" % config.MAX_PULSE_MS)
        self.fault = None
        self.requested = True
        self._request_started = ticks_ms()
        self._pulse_ms = pulse_ms
        self._pulse_deadline = None
        if self.mode == "loopback":
            self.switch.value(1)
        # When already enabled, the pulse is timed from this request.
        if self.enabled and pulse_ms is not None:
            self._pulse_deadline = ticks_add(ticks_ms(), pulse_ms)

    def service(self):
        """Advance trigger, settling and pulse timing without waiting for USB."""
        now = ticks_ms()
        if self._pulse_deadline is not None:
            if ticks_diff(now, self._pulse_deadline) >= 0:
                self.stop()
                return

        trigger_high = bool(self.trigger.value())
        if self.mode == "loopback" and self.requested:
            if not trigger_high and ticks_diff(now, self._request_started) >= config.LOOPBACK_TIMEOUT_MS:
                self.stop()
                self.fault = "J5 loopback did not return high on GP22; check GP16/J5/J1-8 wiring"
                return

        demand = self.requested and (self.mode == "direct" or trigger_high)
        if not demand:
            if self.enabled or self._settle_started is not None:
                self._blank()
            return
        if self.enabled:
            return
        if self._settle_started is None:
            self._write_dac(self.target_code)
            self._settle_started = ticks_ms()
            return
        if ticks_diff(now, self._settle_started) < config.AMPLITUDE_SETTLE_MS:
            return
        self.enable.value(1)
        self.enabled = True
        self._settle_started = None
        if self._pulse_ms is not None and self._pulse_deadline is None:
            self._pulse_deadline = ticks_add(ticks_ms(), self._pulse_ms)

    def status(self):
        """The requested settings and the commanded state, as a dict (printed as JSON by ``status``)."""
        self.service()
        return {
            "mode": self.mode,
            "requested_on": self.requested,
            "enable_command_high": self.enabled,
            "trigger_input_high": bool(self.trigger.value()),
            "gp16_output_high": bool(self.switch.value()) if self.mode == "loopback" else None,
            "frequency_hz": self.frequency_hz,
            "dds_actual_hz": self.frequency_word * config.DDS_MCLK_HZ / (1 << 28),
            "amplitude_percent": self.amplitude_percent,
            "dac_target_code": self.target_code,
            "dac_applied_code": self.applied_code,
            "pulse_ms": self._pulse_ms,
            "fault": self.fault,
        }
