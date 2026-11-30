"""USB command console of the Piezo Rev C controller.

Copy ``config.py``, ``piezo_driver.py`` and this file to the Pico. Each command
is a line of text; ``help`` lists them. Every command except ``status`` and
``help`` is acknowledged with ``OK <command>``; a rejected command prints
``ERROR <message>; output stopped`` and stops the output.
"""

import config
from machine import Pin

# Hold the amplifier off before anything else can fail.
Pin(config.ENABLE_GPIO, Pin.OUT, value=0)

import json
import select
import sys
from time import sleep_ms

from piezo_driver import PiezoController

MAX_LINE = 120

HELP = """Commands, followed by Enter:
  status              Print requested settings and commanded output state
  freq HZ             Set sine frequency, e.g. freq 440000
  amp PERCENT         Set DAC percentage 0..100, e.g. amp 5
  on                  Request continuous output (or permit external trigger)
  off                 Stop output and clear the run request
  pulse MS            Request one timed burst, e.g. pulse 1000
  mode loopback       GP16 drives J5; GP22 must read the trigger back
  mode direct         Software controls output directly; J5 is optional
  mode external       Switch/controller drives J5; GP16 is released
  help                Print this list
  quit                Stop and return to the MicroPython prompt
Startup is OFF, amplitude 0, example frequency 440000 Hz, loopback mode.
Amplitude is a DAC percentage. Measure piezo Vpp on your actual load.
"""


def execute(controller, line):
    """Run one command line. Returns False for ``quit``; raises ValueError for invalid commands."""
    words = line.strip().lower().split()
    if not words:
        return True
    name = words[0]
    if name == "help" and len(words) == 1:
        print(HELP)
        return True
    if name == "status" and len(words) == 1:
        print(json.dumps(controller.status()))
        return True
    if name == "quit" and len(words) == 1:
        controller.stop()
        print("OK stopped; returning to REPL")
        return False
    if name == "off" and len(words) == 1:
        controller.stop()
    elif name == "on" and len(words) == 1:
        controller.start()
    elif name == "freq" and len(words) == 2:
        controller.set_frequency(float(words[1]))
    elif name == "amp" and len(words) == 2:
        controller.set_amplitude(float(words[1]))
    elif name == "pulse" and len(words) == 2:
        controller.start(int(words[1]))
    elif name == "mode" and len(words) == 2:
        controller.set_mode(words[1])
    else:
        raise ValueError("unknown command or wrong argument count; type help")
    controller.service()
    print("OK " + line.strip())
    return True


def run():
    """Service the controller and read commands until ``quit``, Ctrl+C or the USB input closes."""
    controller = None
    try:
        controller = PiezoController()
        poller = select.poll()
        poller.register(sys.stdin, select.POLLIN)
        line = ""
        discard_line = False
        print("Rev C Pico H ready. Output OFF. Type help and press Enter.")

        while True:
            controller.service()
            # Read only the characters already available, so pulses end on time
            # even while a command is half typed.
            events = poller.poll(0)
            if not events:
                sleep_ms(config.POLL_INTERVAL_MS)
                continue
            flags = events[0][1]
            if flags & (select.POLLHUP | select.POLLERR):
                controller.stop()
                print("USB input closed; output stopped")
                break
            if not flags & select.POLLIN:
                continue
            char = sys.stdin.read(1)
            if not char:
                controller.stop()
                break
            if char == "\x03":
                raise KeyboardInterrupt
            if char in ("\r", "\n"):
                if discard_line:
                    line = ""
                    discard_line = False
                    continue
                command = line
                line = ""
                try:
                    if not execute(controller, command):
                        break
                except (ValueError, OverflowError) as error:
                    # A rejected command also stops the output, so mistakes are visible and safe.
                    controller.stop()
                    print("ERROR " + str(error) + "; output stopped")
            elif char in ("\b", "\x7f"):
                line = line[:-1]
            elif not discard_line and 32 <= ord(char) < 127:
                if len(line) >= MAX_LINE:
                    controller.stop()
                    print("ERROR command exceeds %d characters; output stopped" % MAX_LINE)
                    line = ""
                    discard_line = True
                else:
                    line += char
    except KeyboardInterrupt:
        Pin(config.ENABLE_GPIO, Pin.OUT, value=0)
        print("Interrupted; stopping output")
    finally:
        # Drop ENABLE even if initialisation or an SPI transfer failed.
        Pin(config.ENABLE_GPIO, Pin.OUT, value=0)
        if controller is not None:
            try:
                controller.stop()
            finally:
                controller.switch.init(Pin.IN, pull=None)
        else:
            Pin(config.TRIGGER_OUTPUT_GPIO, Pin.IN)


if __name__ == "__main__":
    run()
