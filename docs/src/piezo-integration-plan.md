# Plan: connecting the web UI and the piezo board

Status: plan, 2026-11-30. **The firmware (`firmware/pico-piezo/`) is not to be
changed yet**: phases 1–3 work entirely on the host side (Pi), against the
firmware as it is. Firmware changes are collected in phase 4 for later.

This plan works through the gaps listed in
[Piezo firmware vs. web app API](./piezo-api-comparison.md) (referenced
below as §A1, §D2 …) and turns the piezo board from a manually driven tab
into part of running a job.

## Where things stand

The hardware code now lives in its own package, `src/backend/`:

```text
browser / client.py ──HTTP──► backend/api.py  (/api/motion/*, /api/piezo/*, /api/alignment*, /api/stop)
                                  │
                                  ▼
                           backend.Hardware ───────────────┬──────────────────┐
                              │                            │                  │
                              ▼                            ▼                  ▼
                     MachineService (machine/)     PiezoService (piezo.py)   Alignment
                       └─ GrblController ──USB──► GRBL   └─ PiezoBoard ──USB──► Pico (main.py)
```

`Hardware` is the single place where both boards meet, so every piece of
patchwork below goes there (or into `PiezoService`), never into the Flask
routes or the browser.

Already done with this change:

| Gap | Resolution |
| --- | --- |
| §D1 Stop, Soft reset and the GPIO stop button left the piezo on in direct/loopback mode | `Hardware.stop()` / `Hardware.emergency_stop()` switch the piezo off as well; the toolbar Stop, the Machine tab's Stop and Soft reset (`POST /api/stop`) and the GPIO button use them |
| §E4 `client.py` lacked `piezo_disconnect`, `piezo_command`, `piezo_state` | Added, with `stop()` now stopping both boards |
| Routes spread over `web/api.py` | Hardware routes are in `backend/api.py`, motion under `/api/motion/*` (old paths kept as aliases) |

## Phase 1 — host-side protocol and state fixes (no firmware change)

Goal: the Piezo tab and `PiezoService` behave correctly with the current
firmware, and the simulator matches it closely enough to test against.

| # | Change | Where | Fixes |
| --- | --- | --- | --- |
| 1.1 | `help`: read lines until 150 ms pass with no new line and return them joined, instead of waiting for `OK` | `PiezoBoard.command()` (special case for `help`) | §A1 |
| 1.2 | Refuse `quit` from the console with a message ("quit stops the firmware; unplug or `make pico-pi` to restart it") | `PiezoService.command()` | §A2 |
| 1.3 | Reject non-ASCII and over-120-character lines as `ValueError` → HTTP 400 before writing to the port | `PiezoService.command()` | §A3, firmware `MAX_LINE` |
| 1.4 | Simulator: `pulse` sets `requested`; `on` clears `pulse_ms`; a pulse ends after its time; `amp` that rounds to DAC code 0 stops the output; loopback fault after 50 ms with no trigger | `SimulatedPiezo` | §B1–B4 |
| 1.5 | After `on`/`pulse`, wait `AMPLITUDE_SETTLE_MS + 5` ms (10 ms) before reading `status`, so the first state shows the amplifier enabled | `PiezoService._run()` | §C1 |
| 1.6 | One `threading.RLock` around `_board`, `state` and `_read_at` in every `PiezoService` method | `PiezoService` | §E1 |
| 1.7 | Validate frequency (10 000–1 000 000 Hz) and amplitude (0–100 %) before sending anything, so `PUT /api/piezo` applies all or nothing | `PiezoService.configure()` | §E2 |
| 1.8 | Background poller thread (0.5 s) instead of polling from `snapshot()`; when `/dev/piezo` disappears, mark disconnected and retry opening it every 2 s, then restore the last frequency, amplitude and mode (output stays **off**) | `PiezoService` | §E3 (host half) |
| 1.9 | Piezo tab: show the trigger input, the pulse time left, the actual DDS frequency and the DAC codes; refresh the frequency/amplitude fields from the board unless they have focus | `piezo-panel.js`, `snapshot()` passes the dropped fields | §C2–C4 |

Tests: extend `tests/test_web.py::test_piezo_board` for each simulator rule
(pulse turns on and ends, amp rounding, help, quit refused, all-or-nothing
configure), and a test that unplugging (`SimulatedPiezo` raising on write)
marks the board disconnected and reconnects.

## Phase 2 — piezo as part of a job

Goal: pressing **Run job** produces drops without visiting the Piezo tab, and
the piezo is always off when a job ends, however it ends.

### 2.1 Piezo settings travel with the program

Add a `piezo` section to the plot settings and machine profiles:

```toml
# profiles/microplotter.toml
[piezo]
frequency = 440000     # Hz
amplitude = 5.0        # % of the DAC range
mode = "external"      # GRBL's dispenser output switches the amplifier
required = true        # refuse to start a job without the piezo board
```

The converter writes them into the program header
(`; piezo: frequency=440000 amplitude=5 mode=external`), and
`parse_program` reads them back, so a G-code file saved to a researcher's
project folder keeps its waveform. A G-code file without the comment uses the
profile's values. (Files: `gcode/settings.py`, `gcode/convert.py:_header`,
`gcode/program.py`, Export tab *Piezo* group.)

### 2.2 Arm before, disarm after

`Hardware.run_job()` becomes the only way to start a job and gains a
pre-flight and a guaranteed clean-up:

```text
Hardware.run_job(lines, name, piezo_settings)
  1. pre-flight   motion connected and idle; work zero set (warn if the zero was never
                  set this session); piezo connected (error if required, warning if not)
  2. arm          piezo.configure(mode="external", frequency, amplitude); piezo.on()
                  → the Pico now follows J5, which GRBL drives with M3/M5 (or M8/M9)
  3. run          motion.run_job(lines, …) on the motion worker thread
  4. disarm       piezo.off() when the job completes, is stopped, fails or the
                  motion board disconnects
```

Step 4 needs a job-finished hook: `MachineService` gets an `on_job_end`
listener (it already emits `job` events with `running: false`; `Hardware`
subscribes and disarms). New and changed routes:

| Route | Body | Action |
| --- | --- | --- |
| `POST /api/job` | `{"piezo": "arm" \| "skip"}` | `arm` (default when the board is connected) runs steps 1–4; `skip` runs motion only, e.g. dry runs |
| `POST /api/piezo/arm` | `{"frequency", "amplitude"}` optional | Step 2 alone, for testing with manual G-code |
| `POST /api/piezo/disarm` | | `off` |

The Run job confirmation lists the pre-flight result ("Piezo: 440 kHz, 5 %,
external — armed for the job" or "Piezo board not connected").

### 2.3 Which GRBL output drives J5, and the dwell

Decide and record in the profile (§D2):

* **Output.** GRBL's spindle enable (`M3`/`M5`) or coolant (`M8`/`M9`). The
  coolant pin switches with the planner (synchronised with motion, no spindle
  spin-up delay `$` settings involved), so it is the likelier choice. To be
  confirmed on the shield.
* **Level shifter.** 5 V → 3.3 V into J5 (TODO.md).
* **Dwell.** The amplifier enables after `AMPLITUDE_SETTLE_MS` (5 ms) plus up
  to one 1 ms service loop after J5 rises, so `tool_on_dwell` should be at
  least 0.008 s until measured (phase 3). The profile currently has 0.

### 2.4 Alignment and test drops

With the alignment offset in place (Machine tab › Alignment), add:

* **Drop here** on the Piezo tab: one `pulse` at the current position, for
  checking drop size and the camera-to-tip offset.
* A *calibration* SVG (`examples/test-pattern.svg` has alignment crosses at
  X 3, Y 3 and X 37, Y 27 with the default placement) to print and compare
  with the camera image.

## Phase 3 — validation on the hardware

Run in this order, one variable at a time; record results in `TODO.md`.

1. Firmware banner and `status` polling over USB on the Pi (`make pico-pi`,
   then Connect in the Piezo tab): no timeouts in 10 minutes of polling.
2. Phase 1 behaviours on the real Pico: help, quit refused, settle race gone,
   unplug and replug recovers with output off.
3. Scope on J5 and the amplifier enable: `M8` → enable latency; set
   `tool_on_dwell` from it.
4. Stop paths with the scope on the enable line: toolbar Stop, Machine tab
   Stop, Soft reset, GPIO button, closing the browser mid-job, killing the
   web service (`systemctl stop microplotter`) mid-job.
5. A full job with `test-pattern.svg`, zero set from a marker.

The last item of 4 is expected to **fail** (the output stays on if the Pi
stops talking while GRBL holds J5 high in external mode, or in direct mode at
any time); that is what phase 4.1 is for. Until then the GPIO stop button and
unplugging the amplifier are the safeguards.

## Phase 4 — firmware changes (later, not now)

Collected here so the host-side work above does not paint us into a corner.
Each is backward compatible with the host code from phases 1–3.

| # | Firmware change | Host change it enables |
| --- | --- | --- |
| 4.1 | Host heartbeat: `watchdog MS` arms a timer; any command resets it; expiry calls `stop()` and sets `fault = "host timeout"` | The phase 1.8 poller sends `status` every 0.5 s already; arm `watchdog 2000` on connect (§E3) |
| 4.2 | End `help` output with `OK help` | Drop the 1.1 quiet-period special case |
| 4.3 | `quit` requires `quit confirm` | Drop the 1.2 refusal |
| 4.4 | `version` command and a `firmware` field in `status` | Show the real firmware version instead of the hard-coded `"Piezo Rev C controller (Pico H)"` |
| 4.5 | Machine-readable errors: `ERROR <code> <message>` | Map codes to HTTP 400 vs 409 and to UI hints |
| 4.6 | Optional `arm FREQ AMP` = mode external + freq + amp + on in one command | Atomic step 2 of `run_job` |

## Open questions

* Spindle-enable or coolant output for J5 (2.3)?
* Should the waveform be per program (header comment) or per researcher
  project (a `piezo.toml` next to the files)? The plan assumes per program,
  with the profile as the default.
* Is `required = true` the right default, or should a job without the piezo
  board connected only warn (dry runs, pen tests)?
* Who may run jobs: any browser that can reach the Pi can press Run job and
  arm the piezo (TODO.md: access control).
