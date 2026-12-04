/**
 * Machine tab: connection, job controls, alignment, jog pad, machine commands
 * and console. Requests go to the hardware API under /api/motion and
 * /api/alignment (src/backend/api.py).
 *
 * Machine state comes from the server (see update()). Buttons marked
 * data-enable="idle" work only when connected and not busy; "connected" ones
 * (stop, pause, resume, reset) work whenever connected, including mid-job.
 */

import { attempt, confirmDialog, formatNumber, recall, remember, showStatus } from "./ui.js";


/** The Machine tab; state comes from update() and updateAlignment(), called by the poll in main.js. */
export class MachinePanel {
  /** @param {() => object|null} currentDesign  returns the design shown in the preview */
  constructor(currentDesign) {
    this.currentDesign = currentDesign;
    this.connected = false;
    this.busy = false;
    this.jobRunning = false;
    this.connecting = false;
    this.position = null;
    this.alignment = { offset_x: 0, offset_y: 0, marker: [0, 0] };
    this.$ = (id) => document.getElementById(id);
    this._restorePreferences();
    this._bind();
    this.refreshPorts();
    this._updateEnabled();
  }

  /** True when a jog or command can be sent now. */
  get idle() {
    return this.connected && !this.busy;
  }

  /** Apply the machine part of GET /api/state. */
  update(machine) {
    if (machine.connected !== this.connected) {
      this.$("connect").textContent = machine.connected ? "Disconnect" : "Connect";
      this.connecting = false;
    }
    this.connected = machine.connected;
    this.busy = machine.busy;
    if (machine.connected) this._showConnection(machine.connection);
    this.jobRunning = Boolean(machine.job && machine.job.running);

    const status = machine.status;
    const badge = this.$("state");
    if (this.connecting && !this.connected) {
      badge.dataset.state = "busy";
      badge.textContent = "Connecting…";
    } else {
      badge.dataset.state = status.state;
      badge.textContent = status.state === "disconnected" ? "Disconnected" : status.detail || status.state;
    }
    const position = status.wpos || status.mpos;
    for (const [i, axis] of ["x", "y", "z"].entries()) {
      this.$(`dro-${axis}`).textContent = position && position.length > i ? position[i].toFixed(3) : "—";
    }
    this.position = position;

    const job = machine.job;
    const percent = job && job.total ? Math.round((100 * job.done) / job.total) : 0;
    this.$("job-bar").style.width = `${percent}%`;
    this.$("job-text").textContent = job ? `${job.done}/${job.total} lines  ${percent}%` : "";
    this._updateEnabled();
    return position;
  }

  /** Show the loaded program's name next to Load file… */
  showDesign(design) {
    const label = this.$("job-file");
    const loaded = Boolean(design?.program.step_count);
    label.textContent = loaded ? `${design.name}${design.edited ? " (edited)" : ""}` : design?.svg ? `${design.svg.name} (not converted)` : "None loaded";
    label.title = loaded ? design.program.summary : "";
    label.classList.toggle("loaded", loaded);
  }

  /** Apply the alignment part of GET /api/state (shared by every browser). */
  updateAlignment(alignment) {
    if (!alignment) return;
    this.alignment = alignment;
    for (const [axis, key] of [["x", "offset_x"], ["y", "offset_y"]]) {
      const input = this.$(`align-${axis}`);
      if (document.activeElement !== input && Number(input.value) !== alignment[key]) input.value = formatNumber(input, alignment[key]);
    }
  }

  /** Jog one step in direction (dx, dy, dz), each −1, 0 or 1; used by the pads and the keyboard. */
  jog(dx, dy, dz = 0) {
    if (!this.idle) {
      showStatus(this.connected ? "Machine is busy" : "Connect to the machine first");
      return;
    }
    const step = Number(this.$("jog-step").value);
    const stepZ = Number(this.$("jog-step-z").value);
    const feed = Number(this.$("jog-feed").value);
    attempt("POST", "/api/motion/jog", { dx: dx * step, dy: dy * step, dz: dz * stepZ, feed });
  }

  /** Cancel a jog that is still moving. */
  jogCancel() {
    if (this.connected) attempt("POST", "/api/motion/jog_cancel");
  }

  /** Reload the serial port suggestions. */
  async refreshPorts() {
    const ports = await attempt("GET", "/api/motion/ports");
    if (!ports) return;
    this.$("port-list").replaceChildren(...ports.map((p) => new Option(p.description, p.device)));
    if (!this.$("port").value && ports.length) this.$("port").value = ports[0].device;
  }

  _restorePreferences() {
    this.$("board").value = recall("board", "grbl");
    this.$("port").value = recall("port", "");
    this.$("baud").value = recall("baud", "115200");
    this.$("duet-host").value = recall("duetHost", "");
    const step = this.$("jog-step");
    const stepZ = this.$("jog-step-z");
    const feed = this.$("jog-feed");
    step.value = formatNumber(step, recall("jogStep", 1));
    stepZ.value = formatNumber(stepZ, recall("jogStepZ", 0.1));
    feed.value = formatNumber(feed, recall("jogFeed", 500));
    this._showBoardFields();
    this._markPreset();
  }

  _bind() {
    this.$("board").addEventListener("change", () => {
      remember("board", this.$("board").value);
      this._showBoardFields();
    });
    this.$("ports-refresh").addEventListener("click", () => this.refreshPorts());
    this.$("connect").addEventListener("click", () => this._toggleConnection());

    this.$("run-job").addEventListener("click", () => this._runJob());
    for (const button of document.querySelectorAll("#tab-machine [data-action]")) {
      button.addEventListener("click", () => {
        // Stop and Soft reset also switch the piezo off, whatever its trigger mode (see Hardware.stop).
        const action = button.dataset.action;
        if (action === "stop") attempt("POST", "/api/stop");
        else if (action === "reset") attempt("POST", "/api/stop", { immediate: true });
        else attempt("POST", `/api/motion/${action}`);
      });
    }

    for (const button of document.querySelectorAll("#tab-machine [data-jog]")) {
      const [dx, dy, dz] = button.dataset.jog.split(",").map(Number);
      button.addEventListener("click", () => this.jog(dx, dy, dz));
    }
    for (const button of document.querySelectorAll("#tab-machine [data-zero]")) {
      button.addEventListener("click", () => attempt("POST", "/api/motion/zero", { axes: button.dataset.zero }));
    }
    for (const axis of ["x", "y"]) {
      this.$(`align-${axis}`).addEventListener("change", () => this._saveOffset());
    }
    this.$("align-reset").addEventListener("click", () => {
      this.$("align-x").value = formatNumber(this.$("align-x"), 0);
      this.$("align-y").value = formatNumber(this.$("align-y"), 0);
      this._saveOffset();
    });
    this.$("align-zero").addEventListener("click", () => this._zeroFromMarker());
    this.$("align-goto").addEventListener("click", () => attempt("POST", "/api/alignment/goto", { feed: Number(this.$("jog-feed").value) }));
    this.$("move-go").addEventListener("click", () => this._moveTo());
    this.$("move-here").addEventListener("click", () => {
      for (const [i, axis] of ["x", "y", "z"].entries()) {
        this.$(`move-${axis}`).value = this.position && this.position.length > i ? this.position[i].toFixed(3) : "";
      }
    });
    this.$("jog-step-z").addEventListener("change", () => remember("jogStepZ", Number(this.$("jog-step-z").value)));
    this.$("jog-stop").addEventListener("click", () => this.jogCancel());
    for (const button of this.$("step-presets").querySelectorAll("[data-step]")) {
      button.addEventListener("click", () => {
        this.$("jog-step").value = formatNumber(this.$("jog-step"), button.dataset.step);
        this._stepChanged();
      });
    }
    this.$("jog-step").addEventListener("change", () => this._stepChanged());
    this.$("jog-feed").addEventListener("change", () => remember("jogFeed", Number(this.$("jog-feed").value)));

    this.$("console").addEventListener("submit", async (event) => {
      event.preventDefault();
      const input = this.$("console-input");
      const line = input.value.trim();
      if (!line) return;
      showStatus(`> ${line}`, "command");
      if (await attempt("POST", "/api/motion/command", { line })) input.value = "";
    });
  }

  async _toggleConnection() {
    if (this.connected) {
      await attempt("POST", "/api/motion/disconnect");
      return;
    }
    const board = this.$("board").value;
    let body;
    if (board === "grbl") {
      body = { kind: "grbl", port: this.$("port").value.trim(), baud: this.$("baud").value.trim() };
      remember("port", body.port);
      remember("baud", body.baud);
      showStatus(`Connecting to ${body.port} @ ${body.baud}…`);
    } else {
      body = { kind: "duet", host: this.$("duet-host").value.trim(), password: this.$("duet-password").value };
      remember("duetHost", body.host);
      showStatus(`Connecting to ${body.host}…`);
    }
    this.connecting = Boolean(await attempt("POST", "/api/motion/connect", body));
  }

  /** Store the start offset entered (shared by every browser). */
  async _saveOffset() {
    const offset = {};
    for (const [axis, key] of [["x", "offset_x"], ["y", "offset_y"]]) {
      const value = this.$(`align-${axis}`).value.trim();
      offset[key] = value === "" ? 0 : Number(value);
    }
    const alignment = await attempt("PUT", "/api/alignment", offset);
    if (alignment) {
      this.updateAlignment(alignment);
      showStatus(`Start offset X ${alignment.offset_x} mm, Y ${alignment.offset_y} mm from the marker`);
    }
  }

  async _zeroFromMarker() {
    // Save an offset still being typed before using it.
    if ([this.$("align-x"), this.$("align-y")].includes(document.activeElement)) await this._saveOffset();
    const position = await attempt("POST", "/api/alignment/zero");
    if (position) showStatus(`Work zero set from the marker: the tip is now at X ${position.x} Y ${position.y}`);
  }

  async _moveTo() {
    const target = {};
    for (const axis of ["x", "y", "z"]) {
      const value = this.$(`move-${axis}`).value.trim();
      if (value !== "") target[axis] = Number(value);
    }
    if (!Object.keys(target).length) {
      showStatus("Enter at least one of X, Y, Z");
      return;
    }
    await attempt("POST", "/api/motion/move", { ...target, feed: Number(this.$("jog-feed").value) });
  }

  async _runJob() {
    const design = this.currentDesign();
    if (!design || !design.program.step_count) {
      showStatus("Load a file first (Load file…)");
      return;
    }
    const program = design.program;
    let text = `Run ${design.name}${design.edited ? " (edited)" : ""}?\n\n${program.summary}`;
    const warnings = [...(design.svg?.warnings ?? []), ...program.warnings.map((w) => `line ${w.line}: ${w.message}`)];
    if (warnings.length) text += `\n\nWarnings:\n• ${warnings.slice(0, 8).join("\n• ")}${warnings.length > 8 ? `\n… and ${warnings.length - 8} more` : ""}`;
    const [ox, oy] = [this.alignment.offset_x, this.alignment.offset_y];
    text += "\n\nThe job starts from the current work zero (X0 Y0)";
    text += ox || oy ? `, ${ox} mm in X and ${oy} mm in Y from the alignment marker if the zero was set from it.` : ".";
    if (await confirmDialog("Run job", text)) await attempt("POST", "/api/job");
  }

  /** While connected, show the connection actually in use (possibly opened from another browser). */
  _showConnection(connection) {
    this.$("board").value = connection.kind;
    if (connection.port) this.$("port").value = connection.port;
    if (connection.baud) this.$("baud").value = connection.baud;
    if (connection.host) this.$("duet-host").value = connection.host;
    this._showBoardFields();
  }

  _showBoardFields() {
    const grbl = this.$("board").value === "grbl";
    for (const row of document.querySelectorAll(".board-grbl")) row.hidden = !grbl;
    for (const row of document.querySelectorAll(".board-duet")) row.hidden = grbl;
  }

  _stepChanged() {
    remember("jogStep", Number(this.$("jog-step").value));
    this._markPreset();
  }

  _markPreset() {
    const step = Number(this.$("jog-step").value);
    for (const button of this.$("step-presets").querySelectorAll("[data-step]")) {
      button.classList.toggle("active", Math.abs(Number(button.dataset.step) - step) < 1e-9);
    }
  }

  _updateEnabled() {
    for (const element of document.querySelectorAll('#tab-machine [data-enable="idle"]')) element.disabled = !this.idle;
    for (const element of document.querySelectorAll('#tab-machine [data-enable="connected"]')) element.disabled = !this.connected;
    for (const button of document.querySelectorAll("#tab-machine [data-jog]")) button.disabled = !this.idle;
    this.$("jog-stop").disabled = !this.connected || this.jobRunning;
    this.$("connect").disabled = this.busy && !this.connected;
    for (const id of ["board", "port", "baud", "duet-host", "duet-password", "ports-refresh"]) {
      this.$(id).disabled = this.connected;
    }
  }
}
