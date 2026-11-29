/**
 * Export tab: shows the plot settings and sends changes to the server.
 *
 * Changes are sent 150 ms after the last edit (as the desktop app's debounce
 * does), and the server's reply, which contains the regenerated program, is
 * passed to onDesign. The settings convert SVG designs; for a program opened
 * as G-code only the bed size (used by the preview) applies.
 */

import { attempt, confirmDialog, formatNumber, showStatus } from "./ui.js";

const PREVIEW_FIELDS = new Set(["bed_width", "bed_height"]);

const DEBOUNCE_MS = 150;

export class ExportPanel {
  /**
   * @param {(design: object) => void} onDesign  called with each updated design
   * @param {(group: string) => string|undefined} colorOf  preview colour of a group
   */
  constructor(onDesign, colorOf) {
    this.form = document.getElementById("settings-form");
    this.onDesign = onDesign;
    this.colorOf = colorOf;
    this.pending = {};
    this.timer = null;
    this.design = null;
    this.groups = [];
    this.include = [];
    this.preset = document.getElementById("field-piezo_preset");
    this.rapid = document.getElementById("rapid");
    this.groupList = document.getElementById("group-list");
    this._bind();
  }

  /** Fill the form from a design returned by the API. */
  show(design) {
    this.design = design;
    const s = design.settings;
    for (const element of this.form.elements) {
      if (!element.name || !(element.name in s) || element === document.activeElement) continue;
      if (element.type === "checkbox") element.checked = Boolean(s[element.name]);
      else if (element.type === "number") element.value = formatNumber(element, s[element.name]);
      else element.value = s[element.name] ?? "";
    }
    const travel = this.field("travel_rate");
    this.rapid.checked = s.travel_rate === null;
    if (s.travel_rate === null && document.activeElement !== travel) travel.value = formatNumber(travel, 1000);
    this._syncPreset();
    this._updateEnabled();
    this.groups = design.groups;
    this.include = s.include;
    this._renderGroups();
  }

  /** The form control for a PlotSettings field. */
  field(name) {
    return this.form.elements.namedItem(name);
  }

  /** Queue changed settings and send them after the debounce delay. */
  queue(changes) {
    Object.assign(this.pending, changes);
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this._send(), DEBOUNCE_MS);
  }

  async _send() {
    const changes = this.pending;
    this.pending = {};
    if (this.design?.source === "svg" && this.design.edited) {
      const proceed = await confirmDialog("Regenerate G-code",
        "Changing this setting rebuilds the G-code from the SVG and discards the hand edits made in the G-code tab.\n\nContinue?");
      if (!proceed) {
        this.show(this.design);
        return;
      }
    }
    const design = await attempt("PUT", "/api/settings", changes);
    this.onDesign(design ?? await attempt("GET", "/api/design"));
  }

  _bind() {
    this.form.addEventListener("submit", (event) => event.preventDefault());
    this.form.addEventListener("change", (event) => {
      const element = event.target;
      if (!element.name || element.closest("#group-list")) return;
      if (element.type === "checkbox") {
        this.queue({ [element.name]: element.checked });
      } else if (element.type === "number") {
        if (element.value === "" || !element.checkValidity()) {
          element.classList.add("is-invalid");
          return;
        }
        element.classList.remove("is-invalid");
        this.queue({ [element.name]: Number(element.value) });
      } else {
        this.queue({ [element.name]: element.value.trim() });
      }
      this._updateEnabled();
    });
    for (const name of ["tool_on", "tool_off"]) this.field(name).addEventListener("input", () => this._syncPreset());

    this.preset.addEventListener("change", () => {
      if (this.preset.value === "custom") return;
      const [on, off] = this.preset.value.split("|");
      this.field("tool_on").value = on;
      this.field("tool_off").value = off;
      this.queue({ tool_on: on, tool_off: off });
    });

    this.rapid.addEventListener("change", () => {
      const travel = this.field("travel_rate");
      this.queue({ travel_rate: this.rapid.checked ? null : Number(travel.value || 1000) });
      this._updateEnabled();
    });

    this.groupList.addEventListener("change", (event) => {
      const checked = [...this.groupList.querySelectorAll("input:checked")].map((box) => box.value);
      if (!checked.length) {
        event.target.checked = true;
        showStatus("At least one group must be plotted");
        return;
      }
      this.include = checked.length === this.groups.length ? [] : checked;
      this.queue({ include: this.include });
    });
  }

  _updateEnabled() {
    const gcodeFile = this.design?.source === "gcode";
    document.getElementById("export-notice").hidden = !gcodeFile;
    for (const element of this.form.elements) {
      if (element.name || element.id) element.disabled = gcodeFile && !PREVIEW_FIELDS.has(element.name);
    }
    if (gcodeFile) return;
    const fit = this.field("scale_mode").value === "fit";
    this.field("align").disabled = fit;
    this.field("scale").disabled = fit;
    this.field("margin").disabled = !fit;
    this.field("travel_rate").disabled = this.rapid.checked;
  }

  _syncPreset() {
    const current = `${this.field("tool_on").value.trim()}|${this.field("tool_off").value.trim()}`;
    const match = [...this.preset.options].find((option) => option.value === current);
    this.preset.value = match ? current : "custom";
  }

  _renderGroups() {
    if (!this.groups.length) {
      this.groupList.innerHTML = '<span class="text-body-secondary">Open a design to list its groups</span>';
      return;
    }
    this.groupList.replaceChildren(...this.groups.map((group) => {
      const label = document.createElement("label");
      label.className = "form-check";
      const box = Object.assign(document.createElement("input"), {
        type: "checkbox",
        className: "form-check-input",
        value: group,
        checked: this.include.length === 0 || this.include.includes(group),
      });
      const swatch = document.createElement("span");
      swatch.className = "group-swatch";
      swatch.style.background = this.colorOf(group) ?? "transparent";
      const text = Object.assign(document.createElement("span"), { className: "form-check-label", textContent: group });
      label.append(box, swatch, text);
      return label;
    }));
  }
}
