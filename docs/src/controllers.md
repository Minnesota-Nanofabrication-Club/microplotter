# Motion controllers

All motion boards are accessed through `clientSide.machine.Controller`. The
web application and the job logic use only this interface and the
board-independent `MachineState`, so another board needs only a new subclass.

| Board | Connection | Class |
| --- | --- | --- |
| Arduino with GRBL 1.1 | USB serial: `/dev/grbl`, `/dev/ttyUSB*`, `/dev/ttyACM*` | `GrblController` |
| Arduino with GRBL 1.1 | Pi UART on GPIO 14/15: `/dev/serial0` | `GrblController` |
| Simulator | port `sim` | `GrblController` with `SimulatedGrbl` |
| Duet 3, RepRapFirmware 3 standalone | Ethernet, HTTP | `DuetController` (not yet tested on hardware) |

## Interface

| Method | Purpose |
| --- | --- |
| `connect()`, `close()`, `is_open` | Connection; `connect` returns a description of the board |
| `poll()` | Refresh `state` while idle |
| `command(line)` | Send one G-code line and wait for it to be accepted |
| `home()`, `unlock()` | Homing cycle; clear an alarm without homing |
| `set_zero(axes)`, `goto_zero()` | Make the current position zero on `axes` (default `XY`); move to X0 Y0 |
| `jog(dx, dy, dz, feed)` | Relative move |
| `move_to(x, y, z, feed)` | Move to a work position; None leaves an axis unchanged |
| `run_job(lines, progress, stop)` | Run a program to completion |
| `pause()`, `resume()`, `jog_cancel()`, `emergency_stop()` | Real-time operations |

Blocking methods are called from one worker thread
(`clientSide.machine.service.MachineService`); the real-time operations may be
called from any thread, also while `run_job` is running.

`MachineState.state` is one of `disconnected`, `idle`, `run`, `hold`, `jog`,
`home`, `alarm`, `door`, `check`, `sleep` and `unknown`; `detail` holds the
board's own wording, and `wpos`/`mpos` the work and machine positions.

## GRBL

GRBL is reached over the Arduino's USB serial port at 115200 baud. The udev
rule installed by `pi-setup.sh` creates `/dev/grbl` for common Arduino and
USB-serial adapters (vendor IDs 2341, 2a03, CH340 1a86:7523, FTDI 0403:6001).

The Pi's UART (`/dev/serial0`, enabled with `pi-setup.sh --uart`) can be used
instead of USB. It uses 3.3 V logic and an Arduino Uno 5 V logic, so the Uno's
TX line needs a level shifter; both boards must share ground.

| Operation | GRBL |
| --- | --- |
| Home | `$H` (requires `$22=1`) |
| Unlock | `$X` |
| Jog | `$J=G91 G21 X… Y… Z… F…` |
| Move to | `$J=G90 G21 X… Y… Z… F…`, so soft limits apply and it can be cancelled |
| Set zero | `G10 L20 P1 X0 Y0 Z0` (selected axes) |
| Pause, resume | `!`, `~` |
| Jog cancel | `0x85` |
| Emergency stop | Soft reset (Ctrl-X); after a reset during motion GRBL reports `ALARM:3` and must be homed or unlocked |

## Simulator

The port name `sim` connects to `SimulatedGrbl`, which implements the serial
interface used by the GRBL protocol code. It reports status, executes `G0`/`G1`
moves in absolute and relative mode, jogs, `G10 L20`, `M0` pauses and `$H`, and
supports feed hold, resume, jog cancel and soft reset. Moves take the time
their feed rate implies, divided by `SPEEDUP` (4), so the head moves visibly
in the preview. It is used by `make dev` and the tests.

## Duet 3

`DuetController` drives a Duet 3 running RepRapFirmware 3 in standalone mode
through its HTTP interface (`rr_connect`, `rr_gcode`, `rr_reply`, `rr_model`,
`rr_upload`). It was written from the RepRapFirmware documentation and has not
yet been tested on a board.

| Function | GRBL | Duet 3 |
| --- | --- | --- |
| Transport | Serial, 115200 baud | HTTP over Ethernet |
| Running a job | Line-by-line streaming | Upload to `0:/gcodes/microplotter.gcode`, start with `M32` |
| Status | `<Idle\|MPos:…>` reports | JSON object model (`state`, `move.axes`, `job`) |
| Home | `$H` | `G28` (runs `homeall.g`) |
| Unlock | `$X` | `M999` (the board restarts) |
| Pause, resume | `!`, `~` | `M25`, `M24` |
| Pause between groups | `M0` | `M226` (`M0` stops the job on RepRapFirmware; the program is rewritten on upload) |
| Jog, move to | `$J=…`, cancelled with `0x85` | `G91`/`G90` with `G1`, cancelled with `M410` |
| Emergency stop | Soft reset | `M112`, followed by `M999` |

Board configuration lives on the Duet's SD card: CNC mode (`M453`) in
`config.g` so that `M3`/`M5` drive the dispenser output, and the homing
macros. The Pi's Ethernet port is used for the computer link, so the Duet is
connected through a USB Ethernet adapter on the Pi or through a shared
network.

How both backends work internally, and the differences that remain between
them, is described in [Motion backend: GRBL and Duet 3](./motion-backend.md).

## GPIO

`clientSide.machine.gpio.PanelIO` adds an optional stop button and status LED
through `gpiozero` (`pi-setup.sh --gpio`). Pins are BCM numbers set with
`MICROPLOTTER_ESTOP_PIN` and `MICROPLOTTER_LED_PIN`.

| Device | Wiring | Behaviour |
| --- | --- | --- |
| Stop button | Between the pin and ground; the internal pull-up is used | Stops the running job and soft-resets the board |
| Status LED | Pin, ~330 Ω resistor, LED, ground | Off: disconnected. On: idle. Slow blink: moving. Fast blink: alarm or door |

The stop button is not an emergency stop. An emergency stop must cut motor
and piezo power in hardware.
