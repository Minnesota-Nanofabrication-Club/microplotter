# Piezo board

The piezo amplifier board (Piezo Rev C) is controlled by a Raspberry Pi Pico H
connected to the Raspberry Pi by USB. The Pico sets the drive frequency
(AD9833) and amplitude (MCP4921 DAC through an AD835 multiplier), enables the
THS3491 amplifier through the Q1/Q2 stage, and reads a trigger input that
lets the GRBL board switch the output in step with motion.

The firmware is in `firmware/pico-piezo/`; its README covers the wiring,
commands, trigger modes, timing limits and bench checks in detail.

## Wiring

| Board connection | Pico | Function |
| --- | --- | --- |
| J1-3 | GP18 | SPI clock |
| J1-4 | GP19 | SPI data |
| J1-5 | GP17 | AD9833 chip select |
| J1-6 | GP20 | MCP4921 chip select |
| J1-7 | GP21 | Amplifier enable, high = on (pulled low on the board) |
| J1-8 | GP22 | Trigger input (3.3 V) |
| J5-1 | GP16 | Trigger output in loopback mode |

The pin note on page 3 of the schematic (GP2/3/5/6/7/8) is out of date; the
table follows page 2.

## Installation

The Pico runs MicroPython. `make pico` copies the firmware (`config.py`,
`piezo_driver.py`, `main.py`) to a Pico connected to the development computer
and restarts it; `make pico-pi` does the same for the Pico connected to the
Raspberry Pi (`/dev/piezo`, after disconnecting it in the Piezo tab). Both use
[mpremote](https://docs.micropython.org/en/latest/reference/mpremote.html).
`make pico-console` opens the firmware's console directly.

## Commands

| Command | Effect |
| --- | --- |
| `status` | One JSON line with the requested and commanded state |
| `freq HZ` | Sine frequency, 10 kHz to 1 MHz |
| `amp PERCENT` | Amplitude in percent of the DAC range; 0 stops the output |
| `on` | Request continuous output (in external mode: allow the trigger to switch it) |
| `off` | Disable the amplifier and set the DAC to 0 |
| `pulse MS` | Request one burst of 1 to 60 000 ms |
| `mode direct` / `loopback` / `external` | Select what switches the amplifier |

Accepted commands are answered `OK <command>`. A rejected command is answered
`ERROR <message>; output stopped`, and the firmware stops the output. `on`
and `pulse` are rejected while the amplitude is 0, and changing the mode
stops the output.

## Trigger modes

| Mode | What switches the amplifier | Use |
| --- | --- | --- |
| `direct` | `on`, `off`, `pulse` | Manual tests from the Piezo tab |
| `loopback` (start-up default) | GP16 drives J5, and the input must read it back within 50 ms | Checking the trigger path |
| `external` | A switch or another controller on J5, once `on` has been sent | Jobs: the GRBL dispenser output drives J5 |

## Synchronisation with motion

USB commands cannot be timed to the motion of a running job, so during a job
the GRBL board switches the dispenser: the program's on/off commands
(`M8`/`M9` on the coolant output, pin A3 of an Arduino Uno running GRBL, or
`M3`/`M5` on the spindle-enable output, chosen in the Export tab) drive J5,
with the Pico in external mode and `on` sent. The Arduino's outputs are 5 V
and J5 accepts 3.3 V, so the connection needs a level shifter or divider; the
GP16 wire must be removed from J5-1 first. The firmware services the trigger
every millisecond and waits 5 ms for the DAC to settle before enabling the
amplifier, which is the switching latency to allow for (with `tool_on_dwell`).

## Software

| Interface | Use |
| --- | --- |
| Piezo tab of the web interface | Connection, on/off/pulse, frequency, amplitude, mode, console |
| `/api/piezo…` endpoints | HTTP (see [Web API](./web-api.md#piezo-board)) |
| `clientSide.client.Microplotter.piezo_*` | Python scripts on any computer |
| `clientSide.piezo.PiezoBoard` | Direct serial access on the Pi |

The web service reads `status` at most twice a second while the board is
connected, so pulses ending and trigger changes appear in the Piezo tab. Port
`sim` connects to `SimulatedPiezo`, which follows the firmware's command rules,
for development and tests.
