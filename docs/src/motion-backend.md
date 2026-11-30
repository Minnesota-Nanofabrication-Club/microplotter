# Motion backend: GRBL and Duet 3

This page describes how a click in the browser becomes motion on the
machine, how the GRBL and Duet 3 implementations work, and where code goes
when the two are extended or reconciled.

## Layers

```text
browser ──HTTP──► backend/api.py ──► backend/hardware.py ──► machine/service.py ──► machine/base.py (Controller)
                   (Flask)            Hardware               MachineService         ├── machine/grbl.py  GrblController ──► machine/grbl_protocol.py  Grbl ──► pyserial ──► Arduino
                                  one worker thread      │                                        (or machine/sim.py SimulatedGrbl)
                                                         └── machine/duet.py  DuetController ──► urllib (HTTP) ──► Duet 3
```

| Layer | File | Responsibility |
| --- | --- | --- |
| HTTP API | `backend/api.py` | Validates requests, calls `Hardware`, turns `MachineError` into HTTP 409 |
| Hardware | `backend/hardware.py` | Owns the motion and piezo services and the alignment; operations involving both boards (stop, zero from a marker) |
| Service | `machine/service.py` | Owns the connected `Controller`; runs blocking work on one worker thread; polls status; keeps the log and job progress |
| Interface | `machine/base.py` | `Controller` (abstract methods), `MachineState`, `MachineError`, `JobCancelled` |
| GRBL | `machine/grbl.py`, `machine/grbl_protocol.py` | Command translation in `GrblController`; serial protocol, streaming and status parsing in `Grbl` |
| Duet 3 | `machine/duet.py` | HTTP requests, job upload, object-model polling and command translation |
| Simulator | `machine/sim.py` | A pretend GRBL serial port, used by `make dev` and the tests |

The rest of the application sees only `Controller` and `MachineState`. A
controller does not know about Flask, threads other than its own, or the
browser.

## Threading

`MachineService` starts one worker thread. Operations are of two kinds:

- **Queued** (`connect`, `command`, `home`, `unlock`, `set_zero`,
  `goto_zero`, `jog`, `move_to`, `run_job`): put on a queue and executed one
  at a time by the worker. While one runs, `busy` is true and the service does
  not poll. `run_job` keeps the worker for the whole job.
- **Real-time** (`pause`, `resume`, `jog_cancel`, `emergency_stop`): called
  directly from the HTTP request thread, also while a job runs on the worker.
  Implementations must therefore be safe to call concurrently with the queued
  methods. GRBL's serial writes are serialised by a lock in `Grbl._write`;
  the Duet's HTTP requests by a lock in `DuetController._request`.

While idle, the worker calls `controller.poll()` every 0.25 s. Status and
messages reach the service through the `on_status` and `on_message`
callbacks, which the web page reads from `GET /api/state`.

Stopping a job sets a `threading.Event` that the controller's `run_job` loop
checks; the controller then stops the machine in its own way and raises
`JobCancelled`.

## The Controller interface

| Method | Kind | Contract |
| --- | --- | --- |
| `connect() -> str` | queued | Open the connection; return a one-line description |
| `close()` | queued | Close it |
| `is_open` | property | True while connected |
| `poll()` | queued | Refresh the state and report it through `on_status` |
| `command(line, timeout) -> list[str]` | queued | Send one line, wait until accepted, return replies; raise `MachineError` on rejection |
| `home()`, `unlock()` | queued | Homing cycle; clear an alarm without homing |
| `set_zero(axes)`, `goto_zero()` | queued | Work zero on the given axes (`G10 L20 P1`); move to X0 Y0. Implemented in the base class |
| `jog(dx, dy, dz, feed)` | queued | Relative, cancellable move |
| `move_to(x, y, z, feed)` | queued | Absolute move in work coordinates; None leaves an axis unchanged |
| `run_job(lines, progress, stop)` | queued | Run a program to completion, report `progress(done, total)`, honour `stop` |
| `pause()`, `resume()` | real-time | Hold and continue (also after a program pause) |
| `jog_cancel()` | real-time | Stop a jog in progress |
| `emergency_stop()` | real-time | Stop everything now and switch outputs off |

`MachineState.state` is one of `disconnected`, `idle`, `run`, `hold`, `jog`,
`home`, `alarm`, `door`, `check`, `sleep`, `unknown`; each controller maps its
board's states onto these. `detail` keeps the board's own wording, `wpos` and
`mpos` the positions.

## GRBL implementation

`machine/grbl_protocol.py` contains the serial protocol (`Grbl`); `machine/grbl.py`
adapts it to the interface (`GrblController`).

**Connecting.** The port is opened at 115200 baud. Opening the port resets an
Arduino Uno, which prints its banner (`Grbl 1.1h ['$' for help]`) after
1–2 s; boards that do not reset are sent Ctrl-X. Without a banner the
connection fails.

**Commands.** `command(line)` strips comments and spaces (`clean_line`),
sends the line, and reads until `ok` (success), `error:N` or `ALARM:N`
(raised as `MachineError` with the meaning of the code from the `ERRORS` and
`ALARMS` tables). `$H` gets a two-minute timeout.

**Streaming (`run_job`).** GRBL has a 128-byte receive buffer. The streamer
keeps a queue of the byte counts of lines sent but not yet acknowledged and
sends the next line whenever it fits (*character counting*), which keeps the
motion planner full so motion does not stall between lines. Each `ok`
releases the oldest line's bytes and advances progress. A status query `?` is
sent every 0.25 s. An `error:N` stops the machine and names the offending
line; an `ALARM` aborts. After the last `ok` the streamer waits until GRBL
reports `Idle`.

**Real-time commands** are single bytes that bypass the buffer: `?` status,
`!` feed hold, `~` cycle start, `0x85` jog cancel, Ctrl-X (0x18) soft reset.

**Stopping a job.** Feed hold, wait until the state is `Hold:0`, `Idle` or
`Alarm`, then soft reset. The reset clears the buffers and switches the
spindle and coolant outputs (the dispenser) off; the position is kept
because motion had stopped. An immediate soft reset during motion (the
*Soft reset* button) can lose steps, and GRBL then reports `ALARM:3`.

**Status.** Reports look like `<Idle|MPos:1.000,2.000,0.000|FS:0,0|WCO:0.000,0.000,0.000>`.
GRBL sends either `MPos` or `WPos` and only occasionally the work offset
`WCO`, so `parse_status` keeps the last offset and computes the missing
position.

**Translations.**

| Operation | GRBL |
| --- | --- |
| Home | `$H` |
| Unlock | `$X` |
| Jog | `$J=G91 G21 X… Y… Z… F…` |
| Move to | `$J=G90 G21 X… Y… Z… F…` (a jog, so soft limits apply and `0x85` cancels it) |
| Work zero | `G10 L20 P1 X0 Y0 Z0` |
| Pause, resume | `!`, `~` |
| Emergency stop | Ctrl-X |

## Duet 3 implementation

`machine/duet.py` talks to a Duet 3 running RepRapFirmware 3 in standalone
mode over HTTP, using the `rr_*` requests of its built-in web server. It was
written from the RepRapFirmware documentation and has not yet run against a
board.

**Connecting.** `GET /rr_connect?password=…&time=…` returns `err` (0 = success,
1 = wrong password) and, on RepRapFirmware 3.5, a `sessionKey` that is sent
as the `X-Session-Key` header on every later request. The board name and
firmware version come from the object model (`rr_model?key=boards`).

**Commands.** `GET /rr_gcode?gcode=…` queues G-code (several lines may be
joined with newlines); `GET /rr_reply` returns the replies. `command` sends,
then polls replies and state until the machine is idle, and raises
`MachineError` for replies starting with `Error`.

**Status.** `GET /rr_model?key=state` gives `status` (`idle`, `busy`,
`processing`, `paused`, `halted`, …) and any message box; `key=move.axes`
gives each axis's `userPosition` (work) and `machinePosition`. These are
mapped to `MachineState`.

**Jobs.** The program is uploaded with `POST /rr_upload?name=0:/gcodes/microplotter.gcode`
and started with `M32 "0:/gcodes/microplotter.gcode"`. `run_job` polls
`state` and `job` (`filePosition` against `file.size` gives the progress)
until the machine is idle again; `halted` raises `MachineError`. Stopping
sends `M25` (pause) and then `M0` (cancel the paused job). Before upload,
`rrf_program` rewrites `M0` lines to `M226`, because `M0` stops a job on
RepRapFirmware while GRBL treats it as a pause.

**Translations.**

| Operation | GRBL | Duet 3 / RepRapFirmware |
| --- | --- | --- |
| Transport | Serial, character-counting stream | HTTP; file upload and `M32` |
| Status | `<…>` report on `?` | JSON object model, polled |
| Home | `$H` | `G28` (runs `homeall.g`) |
| Unlock | `$X` | `M999` (restarts the board) |
| Jog | `$J=G91 …`, cancelled by `0x85` | `G91` / `G1 …` / `G90`, cancelled by `M410` |
| Move to | `$J=G90 …` | `G90` / `G1 …` |
| Pause, resume | `!`, `~` | `M25`, `M24` |
| Program pause | `M0` | `M226` |
| Emergency stop | Ctrl-X | `M112` (then `M999`) |
| Dwell | `G4 P<seconds>` | `G4 S<seconds>` (`P` is milliseconds) |
| Steps/mm, limits | `$100`–`$132` in EEPROM | `M92`, `M208` … in `config.g` |
| Dispenser output | Spindle enable or coolant pin | Requires CNC mode, `M453` in `config.g` |

The G-code writer produces either dialect directly (Export tab, *G-code
for*), so a program generated for the Duet already uses `M226` and `G4 S`.

## Known differences still to reconcile

These are the places where the two backends do not yet behave the same, and
where hand-written code is expected:

- **Progress.** GRBL reports acknowledged lines; the Duet reports the file
  position, which `DuetController` converts to an approximate line count.
  The preview's done/remaining colouring is exact only for GRBL.
- **Jog cancel.** `M410` abandons all queued moves, not only the jog, and
  RepRapFirmware has no jog mode with soft-limit rejection like `$J`.
- **Command completion.** `DuetController.command` waits for the state to
  return to idle; long moves sent through the console can exceed its
  timeout.
- **Real-time behaviour.** HTTP requests take milliseconds to tens of
  milliseconds; the GRBL real-time bytes act within one serial byte time.
- **Alarm recovery.** GRBL needs `$X` or `$H` after an alarm; RepRapFirmware
  needs `M999`, which restarts the board and drops the HTTP session, so
  `unlock` should reconnect afterwards.
- **Board configuration.** GRBL settings are queried and changed with `$$`
  and `$n=value` from the console; the Duet's live in `config.g` and are not
  managed by this software.
- **Session expiry.** RepRapFirmware drops HTTP sessions after a period
  without requests; polling keeps the session alive only while connected and
  idle polling runs.

## Adding or changing a backend

1. Subclass `Controller` in `machine/<board>.py` and implement every abstract
   method; map the board's states in `poll()`.
2. Raise `MachineError` (or `JobCancelled` from `run_job`) for every failure;
   the service logs it and the API returns 409.
3. Keep real-time methods safe to call from another thread.
4. Register the kind in `make_controller` (`machine/service.py`) and the
   parameters it needs in `POST /api/connect` (`web/api.py`) and the Machine
   tab (`templates/_machine_panel.html`, `static/js/machine-panel.js`).
5. Add a G-code dialect, if needed, to `FLAVOR_COMMANDS` and `FLAVORS`
   (`gcode/convert.py`, `gcode/settings.py`).
6. Test against a fake transport, as `tests/test_grbl.py` does with a fake
   serial port and `tests/test_machine.py` with the simulator.
