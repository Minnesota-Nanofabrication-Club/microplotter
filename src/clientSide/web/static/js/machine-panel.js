/**
 * Machine tab: connection, job controls, jog pad, machine commands and console.
 *
 * Machine state comes from the server (see update()). Buttons marked
 * data-enable="idle" work only when connected and not busy; "connected" ones
 * (stop, pause, resume, reset) work whenever connected, including mid-job.
 */

import { attempt, confirmDialog, formatNumber, recall, remember, showStatus } from "./ui.js";


export class MachinePanel {
  /** @param {() => object|null} currentDesign  returns the design shown in the preview */
  constructor(currentDesign) {
    this.currentDesign = currentDesign;
    this.connected = false;
    this.busy = false;
    this.jobRunning = false;
    this.connecting = false;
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
    this.$("dro-x").textContent = position ? position[0].toFixed(3) : "—";
    this.$("dro-y").textContent = position ? position[1].toFixed(3) : "—";

    const job = machine.job;
    const percent = job && job.total ? Math.round((100 * job.done) / job.total) : 0;
    this.$("job-bar").style.width = `${percent}%`;
    this.$("job-text").textContent = job ? `${job.done}/${job.total} lines  ${percent}%` : "";
    this._updateEnabled();
    return position;
  }

  /** Jog one step in direction (dx, dy), each −1, 0 or 1; used by the pad and keyboard shortcuts. */
  jog(dx, dy) {
    if (!this.idle) {
      showStatus(this.connected ? "Machine is busy" : "Connect to the machine first");
      return;
    }
    const step = Number(this.$("jog-step").value);
    const feed = Number(this.$("jog-feed").value);
    attempt("POST", "/api/jog", { dx: dx * step, dy: dy * step, feed });
  }

  /** Cancel a jog that is still moving. */
  jogCancel() {
    if (this.connected) attempt("POST", "/api/action/jog_cancel");
  }

  /** Reload the serial port suggestions. */
  async refreshPorts() {
    const ports = await attempt("GET", "/api/ports");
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
    const feed = this.$("jog-feed");
    step.value = formatNumber(step, recall("jogStep", 1));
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
      button.addEventListener("click", () => attempt("POST", `/api/action/${button.dataset.action}`));
    }

    for (const button of document.querySelectorAll(".jog-pad [data-jog]")) {
      const [dx, dy] = button.dataset.jog.split(",").map(Number);
      button.addEventListener("click", () => this.jog(dx, dy));
    }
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
      if (await attempt("POST", "/api/command", { line })) input.value = "";
    });
  }

  async _toggleConnection() {
    if (this.connected) {
      await attempt("POST", "/api/disconnect");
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
    this.connecting = Boolean(await attempt("POST", "/api/connect", body));
  }

  async _runJob() {
    const design = this.currentDesign();
    if (!design || !design.job || !design.job.toolpaths.length) {
      showStatus("Open an SVG design first");
      return;
    }
    let text = `Plot ${design.name}?\n\n${design.job.summary}`;
    if (design.job.warnings.length) text += `\n\nWarnings:\n• ${design.job.warnings.join("\n• ")}`;
    text += "\n\nThe job starts from the current work zero (X0 Y0).";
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
    for (const button of document.querySelectorAll(".jog-pad [data-jog]")) button.disabled = !this.idle;
    this.$("jog-stop").disabled = !this.connected || this.jobRunning;
    this.$("connect").disabled = this.busy && !this.connected;
    for (const id of ["board", "port", "baud", "duet-host", "duet-password", "ports-refresh"]) {
      this.$(id).disabled = this.connected;
    }
  }
}
