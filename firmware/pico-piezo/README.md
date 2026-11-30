# Piezo Rev C firmware (Raspberry Pi Pico H)

MicroPython firmware for the Pico that controls the Piezo Rev C board: the
AD9833 sine generator (frequency), the MCP4921 DAC (amplitude, through the
AD835 multiplier), and the Q1/Q2 enable stage of the THS3491 amplifier. It
accepts text commands over USB; the microplotter's web service uses the same
commands (`src/clientSide/piezo.py`, Piezo tab).

The program starts with the amplifier disabled, DAC code 0, loopback trigger
mode and a frequency of 440 kHz.

| File | Contents |
| --- | --- |
| `config.py` | GPIO assignments, DDS clock, frequency range, start-up settings |
| `piezo_driver.py` | Chip commands, amplifier enable, trigger modes, pulse timing |
| `main.py` | USB command console; starts automatically |

## Wiring

Pin numbers are for the Pico H seen from the component side with USB at the
top; J1 and J5 connect to its right-hand header.

| Board connection | Pico signal | Physical pin |
| --- | --- | --- |
| J1-1 `+3V3` | 3V3(OUT) | 36 |
| J1-2 `GND` | GND | 23 |
| J1-3 `SPI_SCK_EXT` | GP18 | 24 |
| J1-4 `SPI_MOSI_EXT` | GP19 | 25 |
| J1-5 `DDS_CS_N_EXT` | GP17 | 22 |
| J1-6 `DAC_CS_N_EXT` | GP20 | 26 |
| J1-7 `ENABLE_EXT` | GP21 | 27 |
| J1-8 `TRIG_GPIO_EXT` | GP22, input | 29 |
| J5-1 `EXT_TRIG` | GP16, output in loopback mode | 21 |
| J5-2 `GND` | GND | 28 |

GP0 (physical pin 1) is reserved as the unused SPI receive pin and stays
unconnected; naming it stops SPI0 from claiming GP16. Neither chip returns data.

The analog supplies enter at J2: +12 V, −12 V, +5 V, −5 V and GND on pins 1
to 5. All rails must be present together while the board operates, and wiring
is changed with the supplies off. The Pico is powered over USB.

The wiring follows page 2 of `Piezo_RevC_Overall_Circuit.pdf` (version 1).
The GP2/GP3/GP5/GP6/GP7/GP8 note on page 3 is out of date.

## Installation

The Pico runs MicroPython (the build for the original Raspberry Pi Pico,
<https://micropython.org/download/RPI_PICO/>, which the Pico H uses). The
three files are copied to the root of its filesystem with
[mpremote](https://docs.micropython.org/en/latest/reference/mpremote.html),
run through `uvx`, and the Pico is restarted:

| Command (repository root) | Pico connected to |
| --- | --- |
| `make pico` | this computer; `PICO_PORT=/dev/ttyACM0` selects the port if several devices are present |
| `make pico-pi` | the Raspberry Pi (`/dev/piezo`); the Piezo tab must be disconnected first, because the web service holds the port |
| `make pico-console` | this computer; opens the command console (Ctrl+] exits) |

After the restart the firmware prints
`Rev C Pico H ready. Output OFF. Type help and press Enter.` A `>>>` prompt
means the program is not running; a reset starts it. `quit` and Ctrl+C return
to the prompt. On the Raspberry Pi the Pico appears as `/dev/piezo`.

## Commands

Each command is one line. `status` prints one JSON line, `help` the command
list; every other accepted command is acknowledged with `OK <command>`. A
rejected command prints `ERROR <message>; output stopped` and stops the output.

| Command | Effect |
| --- | --- |
| `status` | Settings, trigger state, commanded enable and fault, as JSON |
| `freq HZ` | Sine frequency, 10 000 to 1 000 000 Hz |
| `amp PERCENT` | Amplitude in percent of the DAC range; `amp 0` stops the output |
| `on` | Request continuous output (in external mode: allow the trigger to switch it) |
| `off` | Disable the amplifier, set the DAC to 0, clear the run request |
| `pulse MS` | Request one burst of 1 to 60 000 ms, timed from the amplifier enable |
| `mode loopback` | GP16 drives J5 and GP22 must read it back |
| `mode direct` | `on`, `off` and `pulse` switch the amplifier; J5 is not used |
| `mode external` | A switch or another controller drives J5; GP16 is released |
| `help` | List the commands |
| `quit` | Stop and return to the MicroPython prompt |

`status` returns:

```json
{"mode": "direct", "requested_on": false, "enable_command_high": false, "trigger_input_high": false,
 "gp16_output_high": null, "frequency_hz": 440000.0, "dds_actual_hz": 439999.9976, "amplitude_percent": 0.0,
 "dac_target_code": 0, "dac_applied_code": 0, "pulse_ms": null, "fault": null}
```

Changing the mode stops the output. Changing the frequency or a non-zero
amplitude blanks the output briefly and restores a running request after the
DAC has settled. `on` during a pulse makes the output continuous; `pulse`
during continuous output starts the burst from that command. `on` and `pulse`
are rejected while the amplitude is 0. The DDS keeps generating its low-level
sine (TP1) while the output is off.

## Trigger modes

**Loopback** (default): `on` raises GP16, which drives J5; the trigger circuit
returns the signal on GP22, and the amplifier is enabled once it reads high.
If GP22 does not read high within 50 ms, the output stops and `status`
reports a loopback fault. A high trigger alone never starts the output.

**Direct**: `on`, `off` and `pulse` switch the amplifier without the trigger
path. Useful for testing the waveform chain on its own.

**External**: a switch or a controller output (0–3.3 V) drives J5; the GP16
wire must be removed from J5-1 first. A switch is wired 3V3(OUT) → switch →
J5-1, with J5-2 to GND. After `mode external`, frequency, amplitude and `on`,
the output follows the trigger: high dispenses, low stops. R19 and the input
pull-down define the low state, and `off` overrides the trigger until the next
`on`. This is the mode for jobs, with the GRBL board's dispenser output driving
J5 through a 5 V to 3.3 V level shifter.

## Amplitude and timing

The DAC command is `0x3000 | code` with `code = round(percent × 4095 / 100)`
(unbuffered VREF, gain 1); the ideal DAC output is `3.3 × code / 4096` V. The
voltage at the piezo depends on the R3/R4 divider, the multiplier, the filter,
the amplifier and the load, and is measured, not inferred from the percentage.

The DDS tuning word is `round(frequency × 2^28 / 25 000 000)`; frequencies are
loaded with RESET set, then FREQ0 (both halves) and PHASE0 = 0, then RESET is
cleared for a sine output. The AD9833 uses SPI mode 2 and the MCP4921 mode 0;
both chip selects are high while the clock mode changes. SPI runs at 1 MHz.

Triggers and pulse ends are serviced in the foreground loop every 1 ms, and
each enable waits 5 ms for the DAC to settle. USB traffic, garbage collection
and interpreter work add latency, so pulses shorter than about 10 ms are not
accurate. In external mode a pulse waits for the trigger and then runs for its
duration by the clock, even if the trigger drops and returns.

The board has no read-back of the chips, the supply rails or the piezo
voltage, so `status` reports commanded states only. Rejected commands, input
errors and exceptions stop the output, and Ctrl+C drops ENABLE. There is no
host heartbeat: continuous output runs until stopped, and whether a closed USB
connection is detected depends on MicroPython.

## Bench checks

The first runs are made with J4 open and the dispensing head disconnected:

```text
status
mode direct
freq 440000
amp 5
pulse 1000
```

| Location | Measurement |
| --- | --- |
| TP1 `DDS_RAW` | DDS sine and frequency (with its DC offset) |
| TP2 `AMP_CTL` | Amplitude control voltage during the pulse |
| TP3 `SINE_FILT` | Filtered sine |
| TP4 `AMP_SINE` | Multiplier output |
| U5 output, before R11 | Amplifier gain, clipping, oscillation |
| TP5 − TP6, J4 fitted, qualified load | Voltage across the load |

TP7 is the ground reference; TP8 is not connected. The head return at TP6
passes through the 1 Ω shunt R13. The power-up procedure, supply limits and
dummy-load qualification are in `Piezo_RevC_Power_and_PCB_Review.pdf`.

## References

- `Piezo_RevC_Overall_Circuit.pdf` (version 1, pages 2–8) and `Piezo_RevC_Power_and_PCB_Review.pdf`
- [AD9833 datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/AD9833.pdf) and
  [AN-1070](https://www.analog.com/en/resources/app-notes/an-1070.html)
- [MCP4901/4911/4921 datasheet](https://ww1.microchip.com/downloads/en/DeviceDoc/22248a.pdf)
- MicroPython [RP2 quick reference](https://docs.micropython.org/en/v1.26.0/rp2/quickref.html),
  [machine.SPI](https://docs.micropython.org/en/v1.26.0/library/machine.SPI.html),
  [select](https://docs.micropython.org/en/v1.26.0/library/select.html)
- [Raspberry Pi Pico pinout](https://pip-assets.raspberrypi.com/categories/610-raspberry-pi-pico/documents/RP-008309-DS-1-Pico-R3-A4-Pinout.pdf)
