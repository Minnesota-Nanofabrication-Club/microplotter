"""MicroPython firmware for the Raspberry Pi Pico on the Piezo Rev C board.

Copy this file to the Pico as ``main.py`` (for example with ``mpremote cp
main.py :main.py``). It reads one command per line from the USB serial port
and answers ``OK ...`` or ``ERR ...``; the protocol is described in
``src/clientSide/piezo.py``.

Pins (Piezo Rev C, cable J1):

====  ===================================================
GP2   SPI0 SCK
GP3   SPI0 MOSI
GP5   AD9833 chip select (sine generator, 25 MHz clock)
GP6   MCP4921 chip select (amplitude DAC)
GP7   amplifier enable, high = on (pulled low on the board)
GP8   trigger input, 3.3 V only (J5)
====  ===================================================

The output starts switched off with zero amplitude. With ``TRIGGER 1`` the
amplifier follows the trigger input, which the GRBL board's dispenser output
drives through a level shifter.
"""

import sys
import time

from machine import SPI, Pin

VERSION = "1"
MCLK_HZ = 25_000_000
MAX_FREQUENCY = 12_500_000
MAX_PULSE_MS = 10_000

spi = SPI(0, baudrate=1_000_000, sck=Pin(2), mosi=Pin(3))
dds_cs = Pin(5, Pin.OUT, value=1)
dac_cs = Pin(6, Pin.OUT, value=1)
enable = Pin(7, Pin.OUT, value=0)
trigger = Pin(8, Pin.IN, Pin.PULL_DOWN)

state = {"on": False, "freq": 100_000.0, "amp": 0.0, "trigger": False}


def write_word(cs, word, polarity):
    """Send a 16-bit word to one chip. The AD9833 needs SPI mode 2, the MCP4921 mode 0."""
    spi.init(baudrate=1_000_000, polarity=polarity, phase=0)
    cs(0)
    spi.write(bytes((word >> 8, word & 0xFF)))
    cs(1)


def set_frequency(hz):
    """Program the AD9833 for a sine wave at ``hz``."""
    word = round(hz * (1 << 28) / MCLK_HZ)
    write_word(dds_cs, 0x2100, 1)                         # 28-bit writes, hold in reset
    write_word(dds_cs, 0x4000 | (word & 0x3FFF), 1)       # FREQ0, low 14 bits
    write_word(dds_cs, 0x4000 | ((word >> 14) & 0x3FFF), 1)  # FREQ0, high 14 bits
    write_word(dds_cs, 0xC000, 1)                         # PHASE0 = 0
    write_word(dds_cs, 0x2000, 1)                         # leave reset, sine output
    state["freq"] = hz


def set_amplitude(percent):
    """Set the MCP4921 output, which scales the sine in the AD835 multiplier."""
    code = round(4095 * percent / 100)
    write_word(dac_cs, 0x3000 | code, 0)                  # DAC A, unbuffered, gain 1, active
    state["amp"] = percent


def set_output(on):
    """Switch the amplifier."""
    enable.value(1 if on else 0)
    state["on"] = bool(on)


def follow_trigger(pin):
    """Trigger interrupt: mirror the input on the amplifier enable."""
    if state["trigger"]:
        set_output(pin.value())


def execute(line):
    """Run one command and return the reply line."""
    name, _, argument = line.strip().upper().partition(" ")
    try:
        if name == "PING":
            return "OK microplotter-piezo " + VERSION
        if name == "STATUS":
            return "OK on={} freq={:g} amp={:g} trigger={}".format(
                int(state["on"]), state["freq"], state["amp"], int(state["trigger"]))
        if name == "ON":
            set_output(True)
            return "OK"
        if name == "OFF":
            set_output(False)
            return "OK"
        if name == "PULSE":
            ms = float(argument)
            if not 0 < ms <= MAX_PULSE_MS:
                return "ERR pulse length out of range"
            set_output(True)
            time.sleep_ms(round(ms))
            set_output(False)
            return "OK"
        if name == "FREQ":
            hz = float(argument)
            if not 1 <= hz <= MAX_FREQUENCY:
                return "ERR frequency out of range"
            set_frequency(hz)
            return "OK"
        if name == "AMP":
            percent = float(argument)
            if not 0 <= percent <= 100:
                return "ERR amplitude out of range"
            set_amplitude(percent)
            return "OK"
        if name == "TRIGGER":
            state["trigger"] = argument.strip() == "1"
            if state["trigger"]:
                set_output(trigger.value())
            return "OK"
    except ValueError:
        return "ERR bad number"
    return "ERR unknown command " + name


def main():
    """Start with the output off, then answer commands forever."""
    set_output(False)
    set_amplitude(0)
    set_frequency(state["freq"])
    trigger.irq(follow_trigger, Pin.IRQ_RISING | Pin.IRQ_FALLING)
    while True:
        line = sys.stdin.readline()
        if line.strip():
            print(execute(line))


main()
