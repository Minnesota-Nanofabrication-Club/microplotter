# Piezo firmware vs. web app API

> Update 2026-11-30: the hardware code moved from `src/clientSide/` to
> `src/backend/` (`backend/piezo.py`, `backend/machine/`, routes in
> `backend/api.py`). §D1 (Stop leaving the piezo on) and §E4 (client gaps) are
> fixed; the rest is scheduled in the
> [integration plan](./piezo-integration-plan.md). Paths below are as they
> were when this report was written.

This report compares the Piezo Rev C MicroPython firmware (`firmware/pico-piezo/main.py`, `piezo_driver.py`, `config.py`) against the web application stack (`src/clientSide/piezo.py`, `src/clientSide/web/api.py`, `src/clientSide/web/static/js/piezo-panel.js`, `src/clientSide/client.py`, and `src/clientSide/machine/service.py`) and catalogs the missing patchwork between them.

## 1. How the firmware API works (`firmware/pico-piezo/`)

The Pico H runs three files (`config.py`, `piezo_driver.py`, `main.py`). On import, `main.py` immediately forces `ENABLE_GPIO` (`GP21`) low before anything else can fail, then instantiates `PiezoController` and enters `run()`.

### Startup defaults (`config.py`, `piezo_driver.py`)

| Setting | Default | Hardware / notes |
| --- | --- | --- |
| `ENABLE_GPIO` | `GP21` (`0` / OFF) | Controls Q1/Q2 enable of THS3491 amplifier |
| `START_FREQUENCY_HZ` | `440_000` Hz | AD9833 sine output (10 kHz – 1 MHz allowed) |
| `START_AMPLITUDE_PERCENT` | `0.0` % | MCP4921 DAC code `0..4095` |
| `DEFAULT_MODE` | `"loopback"` | `GP16` drives `J5`; `GP22` must read it back within `50` ms |
| `AMPLITUDE_SETTLE_MS` | `5` ms | Delay after writing DAC before `ENABLE_GPIO` goes high |
| `POLL_INTERVAL_MS` | `1` ms | Foreground loop sleep when `sys.stdin` has no pending bytes |
| `MAX_PULSE_MS` | `60_000` ms | Upper bound for `pulse MS` |

### Foreground loop and USB framing (`main.py:run`)

`run()` uses `select.poll()` (`poller.poll(0)`) on `sys.stdin` (USB CDC) and reads **one character at a time** so `controller.service()` runs every ~1 ms even while a command is partially typed:

- **Startup banner:** `Rev C Pico H ready. Output OFF. Type help and press Enter.`
- **Line length limit (`MAX_LINE = 120`):** Exceeding 120 printable ASCII chars (`32 <= ord(c) < 127`) immediately calls `controller.stop()`, prints `ERROR command exceeds 120 characters; output stopped`, and discards the remainder of the line until `\r` or `\n`.
- **Line editing & interrupts:** Handles `\b` / `\x7f` (backspace) and `\x03` (`KeyboardInterrupt` -> drops `ENABLE_GPIO`).
- **Disconnect / exit safety:** On `POLLHUP`/`POLLERR`, EOF, `quit`, `KeyboardInterrupt`, or any exception, `finally` drives `ENABLE_GPIO` low, calls `controller.stop()`, and releases `TRIGGER_OUTPUT_GPIO` (`GP16`) to `Pin.IN` (`pull=None`).

### Command protocol (`main.py:execute`)

Input is case-insensitive (`line.strip().lower().split()`). Blank lines are ignored silently. Every command except `help`, `status`, `quit`, and blank lines calls `controller.service()` and prints `OK <original stripped line>`. Any `ValueError` or `OverflowError` calls `controller.stop()` and prints `ERROR <message>; output stopped`.

| Command | Firmware behavior | Reply |
| --- | --- | --- |
| `status` | Calls `controller.service()`, prints 12-field JSON object | `{"mode": ..., ...}` |
| `freq HZ` | `10_000 <= float(HZ) <= 1_000_000`; blanks output (`_blank()`, keeping `requested`), reloads AD9833 (`FREQ0` + `PHASE0 = 0`) | `OK freq ...` |
| `amp PERCENT` | `0.0 <= float(PERCENT) <= 100.0`; `code = int(percent * 4095 / 100 + 0.5)`; if `code == 0` calls `stop()`, else `_blank()` keeping `requested` | `OK amp ...` |
| `on` | Requires `target_code != 0`; sets `requested = True`, `_pulse_ms = None`, clears `fault`, drives `GP16 = 1` in `loopback` | `OK on` |
| `off` | Drives `ENABLE_GPIO = 0`, clears `requested` / `_pulse_ms` / `_pulse_deadline`, lowers `GP16` if `loopback`, writes DAC `0` | `OK off` |
| `pulse MS` | Requires `target_code != 0` and `1 <= int(MS) <= 60_000`; sets `requested = True`, `_pulse_ms = MS`. If already `enabled`, starts deadline immediately; otherwise starts deadline when `ENABLE_GPIO` goes high | `OK pulse ...` |
| `mode M` | `M` in `("loopback", "direct", "external")`; calls `stop()`, clears `fault`, sets `GP16` to `Pin.OUT(0)` (`loopback`) or `Pin.IN(pull=None)` | `OK mode ...` |
| `help` | Prints multi-line `HELP` text | *(no `OK` line)* |
| `quit` | Calls `controller.stop()`, exits `run()` to MicroPython REPL | `OK stopped; returning to REPL` |

### `status` JSON fields vs. `service()` state machine

Calling `controller.service()` advances the state machine:

1. If `_pulse_deadline` has expired (`ticks_diff(now, _pulse_deadline) >= 0`), calls `stop()`.
2. In `loopback` mode while `requested`, if `GP22` does not read high within `LOOPBACK_TIMEOUT_MS` (`50` ms), calls `stop()` and sets `fault`.
3. `demand = self.requested and (self.mode == "direct" or trigger_high)`.
4. If `not demand`, calls `_blank()` (clears `enable` and writes DAC `0`, preserving `requested`).
5. If `demand` and `not enabled`: writes `target_code` to the MCP4921, waits `AMPLITUDE_SETTLE_MS` (`5` ms), then raises `ENABLE_GPIO` and arms `_pulse_deadline` if `_pulse_ms` is set.

Notice that because `execute()` calls `controller.service()` **once** right after `on` or `pulse`, that single call writes the DAC and starts the 5 ms settle timer **without** setting `enable = 1` yet. `ENABLE_GPIO` actually goes high 5 ms later during `run()`'s loop.

---

## 2. How the web app API works

```text
Browser (piezo-panel.js / main.js)       ──HTTP/JSON──►  Flask (web/api.py)
Python script (client.py: Microplotter)  ──HTTP/JSON──►  PiezoService (piezo.py)
                                                            └─► PiezoBoard (pyserial, 115200)
                                                                  ├─► Pico H (main.py over USB)
                                                                  └─► SimulatedPiezo (port="sim")
```

### Layer responsibilities

- **`PiezoBoard` (`src/clientSide/piezo.py`):** Opens the serial port at 115200 baud (`timeout=0.2`, `write_timeout=1`), waits `50` ms, flushes the input buffer, and probes `status` (2.0 s reply deadline). Serial writes/reads in `command()` are guarded by `self._lock`. Lines not starting with `OK`, `{`, or `ERROR` (such as the startup banner) are skipped. `ERROR` replies raise `PiezoError`.
- **`PiezoService` (`src/clientSide/piezo.py`):** Stored in `app.extensions["microplotter"]["piezo"]`. Caches the last `status` dict for `STATUS_INTERVAL = 0.5` s; `snapshot()` refreshes it lazily when stale and drops `self._board = None` if `PiezoError` occurs. Every mutating method runs `_run()`, which calls `self.refresh()` in `finally:`.
- **Flask endpoints (`src/clientSide/web/api.py`):** Validate inputs (`400` on malformed values) and wrap `PiezoService` calls in `call()`, converting `PiezoError` into HTTP `409`.
- **Frontend (`src/clientSide/web/static/js/piezo-panel.js` + `main.js`):** `main.js` polls `GET /api/state` every `250` ms (or `2000` ms when hidden) and feeds `state.piezo` to `PiezoPanel.update()`.

### Endpoint-to-firmware mapping

| HTTP endpoint | `PiezoService` / `PiezoBoard` action | Firmware commands sent | Response |
| --- | --- | --- | --- |
| `GET /api/state` | `piezo.snapshot()` (refreshes `status` if > 0.5 s old) | `status` (at most every 0.5 s) | `{"machine", "piezo", "camera", "design_revision", "log"}` |
| `GET /api/piezo` | `piezo.snapshot()` | `status` (if > 0.5 s old) | Snapshot JSON (see table below) |
| `POST /api/piezo/connect` | `piezo.connect(port)` -> `PiezoBoard.open()` + `refresh()` | `status`, then `status` | Connected snapshot JSON |
| `POST /api/piezo/disconnect` | `piezo.disconnect()` -> `board.close()` | `off` | `{"ok": true}` |
| `POST /api/piezo/on` | `piezo.on()` -> `board.on()` + `refresh()` | `on`, then `status` | `{"ok": true}` |
| `POST /api/piezo/off` | `piezo.off()` -> `board.off()` + `refresh()` | `off`, then `status` | `{"ok": true}` |
| `POST /api/piezo/pulse` | `piezo.pulse(ms)` (whole ms `1..60000`) + `refresh()` | `pulse MS`, then `status` | `{"ok": true}` |
| `PUT /api/piezo` | `piezo.configure(frequency, amplitude, mode)` + `refresh()` | `mode M`, `freq F`, `amp A` (only those supplied), then `status` | Connected snapshot JSON |
| `POST /api/piezo/command` | `piezo.command(line)` + `refresh()` | `<raw line>`, then `status` | `{"reply": "<line>"}` |

### Status payload comparison

| Firmware `status` key | Web `snapshot()` key | Notes |
| --- | --- | --- |
| *(host state)* | `connected`, `port`, `version` | `version` is hardcoded to `"Piezo Rev C controller (Pico H)"` |
| `mode` | `mode` | `"loopback"`, `"direct"`, or `"external"` |
| `requested_on` | `requested` | Output requested (waiting for trigger if `external` & low) |
| `enable_command_high` | `on` | Amplifier enable GPIO (`GP21`) state |
| `trigger_input_high` | `trigger_high` | `GP22` input state |
| `frequency_hz` | `frequency` | Requested frequency in Hz |
| `amplitude_percent` | `amplitude` | Requested amplitude in % |
| `pulse_ms` | `pulse_ms` | Active/requested pulse length, or `null` |
| `fault` | `fault` | Loopback fault message, or `null` |
| `gp16_output_high` | *(dropped)* | Not forwarded by `PiezoService.snapshot()` |
| `dds_actual_hz` | *(dropped)* | Quantized AD9833 output frequency not forwarded |
| `dac_target_code` | *(dropped)* | `0..4095` target code not forwarded |
| `dac_applied_code` | *(dropped)* | `0..4095` currently applied code not forwarded |

---

## 3. Missing patchwork and discrepancies

### A. Protocol & console pitfalls (`PiezoBoard` vs. `main.py`)

1. **`help` in the Piezo Console hangs and errors:**
   `PiezoBoard.command()` only stops reading when a reply starts with `"OK"`, `"{"`, or `"ERROR"`. In `main.py`, `help` prints the multi-line `HELP` banner with no `OK` prefix. Sending `help` from `POST /api/piezo/command` (the Piezo tab's Console input, whose tooltip literally advertises `help`-style commands) reads and discards every line of `HELP`, blocks for the full `2.0` s timeout, and raises `PiezoError("no reply to 'help'")` (HTTP 409). (`SimulatedPiezo` rejects `help` as an unknown command.)
2. **`quit` in the Piezo Console bricks the connection until Pico reset:**
   `main.py` accepts `quit`, prints `OK stopped; returning to REPL`, and exits `run()` back to the MicroPython `>>>` prompt. `POST /api/piezo/command` with `{"line": "quit"}` succeeds on `"OK ..."`, and then `PiezoService.command()`'s `finally: self.refresh()` immediately sends `status` to the MicroPython REPL (`NameError: name 'status' isn't defined`), which times out and disconnects `PiezoService`. Reconnecting cannot recover because `main.py` is no longer running.
3. **Non-ASCII console input is reported as a lost connection:**
   `PiezoBoard.command()` calls `line.encode("ascii")` inside the `try:` block whose `except Exception` raises `"connection to the piezo board lost: ..."`, so typing any non-ASCII character in the console looks like a serial disconnect.

### B. `SimulatedPiezo` (`src/clientSide/piezo.py`) divergences from `main.py` / `piezo_driver.py`

1. **`pulse` never turns on in the simulator (`piezo.py:127`):**
   `SimulatedPiezo._execute` sets `self.requested = name == "on"` for both `"on"` and `"pulse"`. On `pulse 1000`, `name == "on"` is `False`, so `requested_on` and `enable_command_high` stay `False` and there is no pulse deadline timer. (`tests/test_web.py` checks only `status_code == 200` on `/api/piezo/pulse`, so this bug is currently masked.)
2. **`on` does not clear `pulse_ms` in the simulator:**
   Unlike `PiezoController.start(None)` (which resets `self._pulse_ms = None`), `SimulatedPiezo` leaves the previous `self.pulse_ms` populated after `on`.
3. **Near-zero `amp` rounding mismatch:**
   `piezo_driver.py` stops output when the 12-bit DAC code rounds to `0` (`int(percent * 4095 / 100 + 0.5) == 0`, e.g. `amp 0.01`), whereas `SimulatedPiezo` only stops on `value == 0`.
4. **Missing simulator behaviors:**
   `SimulatedPiezo` does not simulate the 5 ms DAC settle delay, loopback timeout fault, `help`, `quit`, or `MAX_LINE = 120`.

### C. Timing & UI state sync gaps

1. **5 ms settle race right after `POST /api/piezo/on` or `/pulse`:**
   Because `main.py` runs `controller.service()` once during `execute()`, the Pico writes the DAC and starts the 5 ms settle timer without raising `GP21` yet. `PiezoService._run()` immediately calls `self.refresh()` (`status`), typically within a couple milliseconds over USB, so the snapshot returned/cached right after clicking **On** on real hardware can report `on: false, requested: true` (causing the UI badge to flash `"Waiting for trigger"` even in `direct` or `loopback` mode) until the next `0.5` s `STATUS_INTERVAL` poll.
2. **Piezo tab Frequency & Amplitude inputs go stale:**
   In `piezo-panel.js`, `_fillWaveform(piezo)` is called only when `connected` transitions from `false` to `true` (and on Connect click). Unlike `#piezo-mode`, which updates on every `update()`, `#piezo-frequency` and `#piezo-amplitude` never update if changed via the Piezo Console, `client.py`, or another browser tab.
3. **`trigger_high` and `pulse_ms` are fetched but never displayed:**
   `GET /api/state` returns both `piezo.trigger_high` and `piezo.pulse_ms`, and `PiezoService.snapshot()` computes them, but `piezo-panel.js` ignores both fields. There is no trigger-input indicator in the Piezo tab to verify external switch or GRBL trigger wiring when output is off.
4. **Dropped diagnostic fields (`dds_actual_hz`, `dac_target_code`, `dac_applied_code`, `gp16_output_high`):**
   Only visible by typing `status` manually in the Piezo Console.

### D. Missing Stop / Job / Profile / Motion patchwork

1. **Stop, Soft Reset, and GPIO E-stop do NOT turn off the Pico:**
   The toolbar Stop button (`index.html`), Machine panel Stop/Soft Reset buttons (`_machine_panel.html`), and `PanelIO` hardware stop button (`machine/gpio.py`) all state in tooltips/docstrings that they switch the piezo off, **but none of them call `PiezoService.off()`**. They rely entirely on GRBL dropping its hardware pin (`M5`/`M9`) while the Pico is in `external` mode. If the user is testing in `direct` or `loopback` mode (or GRBL is disconnected), pressing Stop or the GPIO stop button leaves the piezo amplifier enabled.
2. **No link between `PlotSettings` / `profiles/` / `POST /api/job` and the Pico:**
   - `PlotSettings` (`gcode/settings.py`) only stores G-code dispenser commands (`tool_on`, `tool_off`, `tool_on_dwell`, `tool_off_dwell`), not Pico `frequency`, `amplitude`, or `mode`.
   - `profiles/microplotter.toml` still has `# Which shield output drives the piezo driver is not decided yet.` (provisionally `M3 S1000` / `M5`) and `tool_on_dwell = 0.0` (even though `docs/src/piezo.md` notes at least ~5–6 ms of DAC settle + loop latency).
   - Starting a job (`POST /api/job`) does not verify that the piezo board is connected, in `external` mode, armed with `on`, or at non-zero amplitude, nor does it automatically arm/disarm the Pico around a job.

### E. Concurrency, reliability, and secondary clients

1. **`PiezoService` lacks a service-level lock:**
   Waitress serves requests across 16 threads (`web/__init__.py`). `PiezoBoard` locks `command()`, but `PiezoService` does not lock `self._board`, `self.state`, or `self._read_at` across `snapshot()`, `connect()`, `disconnect()`, and `configure()`. Concurrent calls (e.g., `/api/state` polling `snapshot()` while `disconnect()` or `configure()` runs) can race on `self._board` / `self.state`.
2. **Partial failure in `PUT /api/piezo` (`PiezoService.configure`):**
   `configure()` validates `mode` upfront, but sends `mode`, `frequency`, and `amplitude` sequentially without pre-validating `frequency` or `amplitude`. If `frequency` succeeds and `amplitude` is out of range, the Pico applies the new frequency, stops output on the `amp` error, and `api.py` returns HTTP 409.
3. **No host heartbeat / auto-reconnect:**
   Unlike `MachineService`, `PiezoService` has no background worker/polling thread or USB reconnect logic, and `main.py` has no host watchdog/heartbeat if the Pi stalls without closing USB cleanly.
4. **Python client (`src/clientSide/client.py`) missing endpoints:**
   `Microplotter` wraps `piezo_connect`, `piezo_on`, `piezo_off`, `piezo_pulse`, and `piezo_set`, but is missing `piezo_disconnect()` (`POST /api/piezo/disconnect`), `piezo_command(line)` (`POST /api/piezo/command`), and `piezo_state()` (`GET /api/piezo`, though `state()["piezo"]` covers polling).
5. **Desktop Qt app (`src/clientSide/ui/`) has no piezo integration:**
   Only the web interface supports the piezo board.
6. **Hardware validation & calibration still open (`TODO.md`):**
   Web service + `main.py` on real Pico hardware (banner, `POLLHUP`, 0.5 s polling), GRBL 5 V -> 3.3 V level shifter on `J5` with measured switching latency, and amplitude % -> piezo Vpp calibration have not yet been verified on hardware.
