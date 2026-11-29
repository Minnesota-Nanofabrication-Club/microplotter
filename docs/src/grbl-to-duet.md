# GRBL → Duet 3 migration notes

> Background notes for the planned move from the Arduino/GRBL board to a Duet 3
> (RepRapFirmware). The `DuetController` in `src/clientSide/machine/duet.py`
> follows these translations; it is untested on real hardware.


## 1. Project Goal & Architecture Overview
- **Goal:** Drive a motion control board using a Raspberry Pi 4, starting with a **GRBL** board and later transitioning to a **Duet 3D (RepRapFirmware)** board.
- **Core Difference:** GRBL is a lightweight, real-time serial G-code streamer designed for subtractive manufacturing (CNC/laser). Duet 3D (RepRapFirmware) is a self-contained 32-bit platform designed primarily for 3D printing (with a dedicated CNC/laser mode via `M453`) that executes uploaded files autonomously and exposes a web/API interface.
- **Alternative Note:** For upgrading to 32-bit hardware without rewriting GRBL host software, **grblHAL** or **FluidNC** maintain 100% GRBL protocol compatibility.

## 2. Hardware & Communication Protocols (Raspberry Pi 4)
- **GRBL Setup:**
  - **Physical:** USB cable (virtual serial port) or direct GPIO UART (TX/RX).
  - **Protocol:** Plain-text UART Serial (typically 115200 baud) with a 128-byte RX planner buffer.
  - **Pi Role:** Active line-by-line G-code streamer (`pyserial`, UGS, CNCjs, bCNC).
- **Duet 3D Setup:**
  - **Physical:** High-speed SPI ribbon cable (Duet 3 + DuetPi SBC setup), Ethernet/Wi-Fi, or USB serial.
  - **Protocol:** Duet Software Framework (DSF) over SPI using local Unix sockets, HTTP REST API (`/rr_model`), and WebSockets.
  - **Pi Role:** High-level job supervisor, web server host, and file storage manager.

## 3. Migration Effort & Architecture Strategy
- **Initial GRBL Build:** Low-to-moderate effort (serial I/O, 128-byte character-counting buffer loop, regex status polling).
- **Transition to Duet 3D:** Moderate-to-high rewrite of the transport, execution, and telemetry layers.
- **Mitigation Strategy (Hardware Abstraction Layer):**
  1. Isolate driver calls behind high-level methods (`home()`, `move_to()`, `run_job()`, `get_status()`).
  2. Normalize internal machine state objects so UI/business logic is decoupled from GRBL regex strings or Duet JSON models.
  3. Restrict toolpath generation to universal G-code (`G0`, `G1`, `G2`, `G3`, `G90`/`G91`, `M3`/`M5`), keeping setup/homing/spindle logic inside the driver layer.

## 4. Subsystems Requiring Porting (GRBL -> Duet 3D)
| Subsystem | GRBL Implementation | Duet 3D Implementation | Required Action |
| :--- | :--- | :--- | :--- |
| **Transport** | UART Serial (`115200` baud). | HTTP REST API, WebSockets, or DSF Unix sockets over SPI. | Replace serial loops with HTTP/WebSocket/socket client. |
| **Job Execution** | Line-by-line streaming with 128-byte RX buffer counting (`ok`). | File upload to Pi/SD storage + start command (`M32 "file.gcode"`). | Replace buffer streamer with file upload and job monitor. |
| **Telemetry** | Active polling (`?` every ~150ms) returning `<Idle|MPos:...>` strings. | WebSocket subscription or HTTP GET returning JSON Object Model. | Replace regex string parsers with JSON key lookups. |
| **Overrides** | Single-byte ASCII mid-stream (`!`, `~`, `0x18`). | High-priority M-codes via API (`M25`, `M24`, `M112`). | Map raw byte writes to priority API G-code injections. |
| **Configuration** | EEPROM parameters via serial (`$100=80`, `$110=5000`). | Plain-text G-code scripts (`config.g`, `homeall.g`, `stop.g`) on disk. | Move setup commands out of host code into `.g` files. |

## 5. Specific Command & Logic Translations
- **Homing:** `$H` -> `G28` (requires custom `homeall.g` / axis homing macros on Duet).
- **Unlock / Alarm Reset:** `$X` -> `M999` (or `M562` for specific driver/heater faults).
- **Feed Hold / Resume:** `!` / `~` -> `M25` (pause) / `M24` (resume).
- **Emergency Stop:** `0x18` (Ctrl-X) -> `M112` (halts all motors; requires `M999` to recover).
- **Jogging:** `$J=G91 X10 F1000` (canceled via `0x85`) -> Relative moves (`G91` + `G1` + `G90`) canceled via `M292` / `M410` (quick stop).
- **Probing & CNC Mode:** Enable CNC mode in `config.g` via `M453` (aligns `G0` and `M3`/`M4`/`M5` spindle behavior); configure probes with `M558`; use `G38.2`–`G38.5` or `G30`.
- **Error Handling:** Numeric codes (`error:20`, `ALARM:1`) requiring manual host halt -> Automatic halt with human-readable fault messages in the JSON Object Model (`state.messageBox`, `seqs.reply`).
