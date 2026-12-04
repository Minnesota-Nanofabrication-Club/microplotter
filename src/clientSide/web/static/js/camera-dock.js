/**
 * Camera dock: live view from a camera attached to the Pi, or from any
 * Motion-JPEG URL, with a centre crosshair and snapshots.
 *
 * The Pi has one shared camera; choosing a source switches it for every
 * viewer. The stream is detached while the page is in the background and
 * when the dock is hidden, so the Pi can stop capturing.
 */

import { attempt, recall, remember, showStatus } from "./ui.js";

const URL_SOURCE = "url";

/** The camera dock: source list, live view, crosshair and snapshot. */
export class CameraDock {
  constructor() {
    this.$ = (id) => document.getElementById(id);
    this.select = this.$("camera-source");
    this.image = this.$("camera-image");
    this.view = this.$("camera-view");
    this.running = false;
    this.visible = true;
    this.serverSource = null;
    this.$("camera-url").value = recall("cameraUrl", "");
    this.$("camera-crosshair").checked = recall("cameraCrosshair", true);
    this._bind();
    this.refreshSources();
  }

  /** Apply the camera part of GET /api/state. */
  update(camera) {
    this.serverSource = camera.source;
    if (camera.source && this.select.value !== URL_SOURCE && this.select.value !== camera.source && !this.running) {
      this.select.value = camera.source;
    }
    if (this.running && camera.error && this.select.value !== URL_SOURCE) this._failed(camera.error);
  }

  /** Show or hide the dock; hiding releases the camera, as in the desktop app. */
  setVisible(visible) {
    this.visible = visible;
    if (!visible) this.stop();
  }

  /** Reload the list of cameras attached to the Pi. */
  async refreshSources() {
    const sources = (await attempt("GET", "/api/camera/sources")) ?? [];
    const previous = this.select.value || recall("cameraSource", this.serverSource);
    this.select.replaceChildren(
      ...sources.map((s) => new Option(s.label, s.id)),
      new Option("Network stream (URL)", URL_SOURCE),
    );
    const ids = [...this.select.options].map((o) => o.value);
    this.select.value = ids.includes(previous) ? previous : (this.serverSource ?? ids[0]);
    this._updateControls();
  }

  /** Start the live view from the selected source. */
  async start() {
    const source = this.select.value;
    remember("cameraSource", source);
    let url;
    if (source === URL_SOURCE) {
      url = this.$("camera-url").value.trim();
      if (!url) {
        showStatus("Enter a stream URL first");
        return;
      }
      remember("cameraUrl", url);
    } else {
      if (source !== this.serverSource && !(await attempt("PUT", "/api/camera", { source }))) return;
      this.serverSource = source;
      url = `/api/camera/stream.mjpg?t=${Date.now()}`;
    }
    this.running = true;
    this.streamUrl = url;
    this._message("Starting camera…");
    this._attach();
    showStatus(`Camera: ${this.select.selectedOptions[0].textContent}`);
    this._updateControls();
  }

  /** Stop the live view. */
  stop() {
    this.running = false;
    this._detach();
    this._message("Camera off");
    this._updateControls();
  }

  _attach() {
    if (this.running && document.visibilityState === "visible" && this.visible) this.image.src = this.streamUrl;
  }

  _detach() {
    this.image.removeAttribute("src");
    this.image.hidden = true;
    this.$("crosshair").hidden = true;
  }

  _failed(message) {
    this.stop();
    this._message(message);
    showStatus(`Error: Camera: ${message}`, "error");
  }

  _message(text) {
    const message = this.$("camera-message");
    message.textContent = text;
    message.hidden = false;
  }

  _snapshot() {
    if (this.select.value !== URL_SOURCE) {
      window.location.href = `/api/camera/snapshot.jpg?t=${Date.now()}`;
      showStatus("Saved snapshot");
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = this.image.naturalWidth;
    canvas.height = this.image.naturalHeight;
    try {
      canvas.getContext("2d").drawImage(this.image, 0, 0);
      const link = Object.assign(document.createElement("a"), { href: canvas.toDataURL("image/png"), download: "snapshot.png" });
      link.click();
      showStatus("Saved snapshot");
    } catch {
      window.open(this.streamUrl, "_blank");
      showStatus("The stream does not allow saving frames; opened it in a new tab instead", "warn");
    }
  }

  _placeCrosshair() {
    const crosshair = this.$("crosshair");
    const show = this.$("camera-crosshair").checked && !this.image.hidden && this.image.naturalWidth > 0;
    crosshair.hidden = !show;
    if (!show) return;
    const frame = this.view.getBoundingClientRect();
    const image = this.image.getBoundingClientRect();
    Object.assign(crosshair.style, {
      left: `${image.left - frame.left}px`,
      top: `${image.top - frame.top}px`,
      width: `${image.width}px`,
      height: `${image.height}px`,
    });
  }

  _updateControls() {
    this.$("camera-url").hidden = this.select.value !== URL_SOURCE;
    this.$("camera-toggle").textContent = this.running ? "Stop" : "Start";
    this.$("camera-snapshot").disabled = !this.running;
  }

  _bind() {
    this.$("camera-toggle").addEventListener("click", () => (this.running ? this.stop() : this.start()));
    this.$("camera-refresh").addEventListener("click", () => this.refreshSources());
    this.$("camera-url").addEventListener("keydown", (event) => event.key === "Enter" && this.start());
    this.$("camera-snapshot").addEventListener("click", () => this._snapshot());
    this.$("camera-crosshair").addEventListener("change", (event) => {
      remember("cameraCrosshair", event.target.checked);
      this._placeCrosshair();
    });
    this.select.addEventListener("change", () => {
      this._updateControls();
      if (this.running) this.start();
    });
    this.image.addEventListener("load", () => {
      this.image.hidden = false;
      this.$("camera-message").hidden = true;
      this._placeCrosshair();
    });
    this.image.addEventListener("error", () => {
      if (this.image.getAttribute("src")) this._failed("stream unavailable");
    });
    new ResizeObserver(() => this._placeCrosshair()).observe(this.view);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") this._attach();
      else if (this.running) this._detach();
    });
  }
}
