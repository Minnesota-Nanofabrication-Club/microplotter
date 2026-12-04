/**
 * Export tab: shows the conversion settings and sends changes to the server.
 *
 * Changes are sent 150 ms after the last edit (as the desktop app's debounce
 * does), and the server's reply is passed to onDesign. An unedited conversion
 * is updated by the server; a program edited by hand or opened as G-code is
 * kept and marked out of date until it is converted again.
 */

import { attempt, formatNumber, showStatus } from "./ui.js";

const PREVIEW_FIELDS = new Set(["bed_width", "bed_height"]);

const DEBOUNCE_MS = 150;

/** The Export tab: the conversion settings form, sent to PUT /api/settings as they change. */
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
    this.groups = design.svg?.groups ?? [];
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
    const noSvg = !this.design?.svg;
    document.getElementById("export-notice").hidden = !noSvg;
    for (const element of this.form.elements) {
      if (element.name || element.id) element.disabled = noSvg && !PREVIEW_FIELDS.has(element.name);
    }
    if (noSvg) return;
    const fit = this.field("scale_mode").value === "fit";
    this.field("align").disabled = fit;
    this.field("scale").disabled = fit;
    this.field("margin").disabled = !fit;
    this.field("offset_x").disabled = fit;
    this.field("offset_y").disabled = fit;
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
