# Piezo board

The piezo amplifier board (Piezo Rev C) is controlled by a Raspberry Pi Pico
connected to the Raspberry Pi by USB. The Pico sets the drive waveform and
switches the amplifier; the GRBL board switches the dispenser in step with
motion through the Pico's trigger input.

## Hardware

| Pico pin | Function |
| --- | --- |
| GP2, GP3 | SPI0 clock and data |
| GP5 | Chip select of the AD9833 sine generator (25 MHz clock), which sets the frequency |
| GP6 | Chip select of the MCP4921 12-bit DAC, which sets the amplitude through the AD835 multiplier |
| GP7 | Amplifier (THS3491) enable, high = on; pulled low on the board, so the amplifier is off when the Pico is unplugged |
| GP8 | Trigger input from connector J5, 3.3 V logic only |

The Pico runs `firmware/pico-piezo/main.py` (MicroPython). It is installed by
flashing MicroPython onto the Pico and copying the file as `main.py`, for
example with `mpremote cp firmware/pico-piezo/main.py :main.py`. After start-up
the output is off and the amplitude zero. The udev rule installed by
`pi-setup.sh` makes the Pico available as `/dev/piezo`.

## Synchronisation with motion

Commands from the Pi travel over USB and cannot be timed to the motion of a
running job. During a job the dispenser is therefore switched by the GRBL
board: the program's on/off commands (`M8`/`M9` on the coolant output, or
`M3`/`M5` on the spindle-enable output, set by the Export tab's *Output*)
drive the trigger input, and the Pico mirrors it on the amplifier enable when
trigger mode is on (`TRIGGER 1`, or *Follow the GRBL trigger* in the Piezo
tab). The Arduino's outputs are 5 V, so the connection to J5 needs a level
shifter or a divider to 3.3 V. The coolant output (`M8`/`M9`, pin A3 on an
Arduino Uno running GRBL) is a plain on/off signal, which suits the trigger.

The serial commands set the waveform before a job and switch the output for
manual tests.

## Protocol

The Pico reads one command per line over its USB serial port and answers each
with one line starting with `OK` or `ERR`.

| Command | Reply and effect |
| --- | --- |
| `PING` | `OK microplotter-piezo <version>` |
| `STATUS` | `OK on=<0/1> freq=<Hz> amp=<%> trigger=<0/1>` |
| `ON`, `OFF` | Switch the amplifier output |
| `PULSE <ms>` | Output on for 1 to 10000 ms, then off; the reply follows the pulse |
| `FREQ <Hz>` | Sine frequency, 1 Hz to 12.5 MHz |
| `AMP <percent>` | Amplitude, 0 to 100 % of the DAC range |
| `TRIGGER 1` / `TRIGGER 0` | Let the trigger input switch the output, or not |

Errors: `ERR bad number`, `ERR frequency out of range`, `ERR amplitude out of
range`, `ERR pulse length out of range`, `ERR unknown command <name>`.

## Software

| Interface | Use |
| --- | --- |
| Piezo tab of the web interface | Interactive control |
| `/api/piezo…` endpoints | HTTP (see [Web API](./web-api.md#piezo-board)) |
| `clientSide.client.Microplotter.piezo_*` | Python scripts on any computer |
| `clientSide.piezo.PiezoBoard` | Direct serial access on the Pi |

Port `sim` connects to `SimulatedPiezo`, which implements the protocol for
development and tests.
