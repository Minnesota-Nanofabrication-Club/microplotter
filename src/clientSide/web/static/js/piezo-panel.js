/**
 * Piezo tab: connection to the Pico on the piezo amplifier board, manual
 * output control, and the drive waveform.
 */

import { attempt, formatNumber, recall, remember, showStatus } from "./ui.js";

/** The Piezo tab; state comes from update(), called by the poll in main.js. */
export class PiezoPanel {
  constructor() {
    this.$ = (id) => document.getElementById(id);
    this.connected = false;
    this.$("piezo-port").value = recall("piezoPort", "/dev/piezo");
    const pulse = this.$("piezo-pulse-ms");
    pulse.value = formatNumber(pulse, recall("piezoPulse", 50));
    this._bind();
    this._updateEnabled();
  }

  /** Apply the piezo part of GET /api/state. */
  update(piezo) {
    if (piezo.connected !== this.connected) {
      this.connected = piezo.connected;
      this.$("piezo-connect").textContent = this.connected ? "Disconnect" : "Connect";
      if (this.connected) this._fillWaveform(piezo);
      this._updateEnabled();
    }
    const badge = this.$("piezo-state");
    if (!piezo.connected) {
      badge.dataset.state = "disconnected";
      badge.textContent = "Disconnected";
    } else if (piezo.fault) {
      badge.dataset.state = "alarm";
      badge.textContent = "Fault";
    } else {
      badge.dataset.state = piezo.on ? "run" : piezo.requested ? "hold" : "idle";
      badge.textContent = piezo.on ? "On" : piezo.requested ? "Waiting for trigger" : "Off";
      if (document.activeElement !== this.$("piezo-mode")) this.$("piezo-mode").value = piezo.mode;
    }
    this.$("piezo-version").textContent = !piezo.connected ? ""
      : piezo.fault ? piezo.fault : `${piezo.version} on ${piezo.port}, ${piezo.mode} mode`;
  }

  _fillWaveform(piezo) {
    const frequency = this.$("piezo-frequency");
    const amplitude = this.$("piezo-amplitude");
    frequency.value = formatNumber(frequency, piezo.frequency);
    amplitude.value = formatNumber(amplitude, piezo.amplitude);
  }

  _bind() {
    this.$("piezo-connect").addEventListener("click", async () => {
      if (this.connected) {
        await attempt("POST", "/api/piezo/disconnect");
        return;
      }
      const port = this.$("piezo-port").value.trim();
      remember("piezoPort", port);
      showStatus(`Connecting to the piezo board on ${port}…`);
      const state = await attempt("POST", "/api/piezo/connect", { port });
      if (state) this._fillWaveform(state);
    });
    this.$("piezo-ports-refresh").addEventListener("click", () => document.getElementById("ports-refresh").click());
    this.$("piezo-on").addEventListener("click", () => attempt("POST", "/api/piezo/on"));
    this.$("piezo-off").addEventListener("click", () => attempt("POST", "/api/piezo/off"));
    this.$("piezo-pulse").addEventListener("click", () => {
      const ms = Number(this.$("piezo-pulse-ms").value);
      remember("piezoPulse", ms);
      attempt("POST", "/api/piezo/pulse", { ms });
    });
    this.$("piezo-apply").addEventListener("click", () => attempt("PUT", "/api/piezo", {
      frequency: Number(this.$("piezo-frequency").value),
      amplitude: Number(this.$("piezo-amplitude").value),
    }));
    this.$("piezo-mode").addEventListener("change", (event) => attempt("PUT", "/api/piezo", { mode: event.target.value }));
    this.$("piezo-console").addEventListener("submit", async (event) => {
      event.preventDefault();
      const input = this.$("piezo-console-input");
      const line = input.value.trim();
      if (!line) return;
      const result = await attempt("POST", "/api/piezo/command", { line });
      if (result) {
        showStatus(`piezo> ${line}: ${result.reply}`, "machine");
        input.value = "";
      }
    });
  }

  _updateEnabled() {
    for (const element of document.querySelectorAll("#tab-piezo [data-piezo]")) element.disabled = !this.connected;
    this.$("piezo-port").disabled = this.connected;
  }
}
