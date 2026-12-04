/**
 * Entry point: connects the panels, the editor, menus and keyboard
 * shortcuts, and polls the server for machine state, log entries and changes
 * made from other browsers.
 */

import { CameraDock } from "./camera-dock.js";
import { ExportPanel } from "./export-panel.js";
import { FilesPanel, OpenDialog } from "./files-panel.js";
import { GcodeEditor } from "./gcode-editor.js";
import { dockVisible, initSplitters, restoreDocks, setDockVisible } from "./layout.js";
import { MachinePanel } from "./machine-panel.js";
import { PiezoPanel } from "./piezo-panel.js";
import { Preview, SvgPreview } from "./preview.js";
import { appendLog, attempt, confirmDialog, messageBox, recall, remember, request, showStatus, typingInField } from "./ui.js";

const POLL_MS = 250;
const PX_PER_MM = 96 / 25.4;
const POLL_HIDDEN_MS = 2000;
const MAX_LISTED_WARNINGS = 5;

let design = null;
let lastLogId = 0;
let programRevision = -1;

const preview = new Preview(document.getElementById("preview"));
const svgPreview = new SvgPreview(document.getElementById("svg-preview"));
const editor = new GcodeEditor(document.getElementById("editor"), saveProgram, (line) => preview.setHighlight(line));
const exportPanel = new ExportPanel(showDesign, (group) => preview.colorOf(group));
const machinePanel = new MachinePanel(() => design);
const piezoPanel = new PiezoPanel();
const camera = new CameraDock();
const filesPanel = new FilesPanel(() => design, (next) => showDesign(next, true));
const openDialog = new OpenDialog((next) => {
  showDesign(next, true);
  showStatus(`Loaded ${next.name ?? next.svg?.name}`);
});
let jobRunning = false;

/**
 * Display a design returned by the API: preview, editor warnings, Export tab and header.
 * @param {object|null} next
 * @param {boolean} refit  zoom the preview to fit
 */
function showDesign(next, refit = false) {
  if (!next) return;
  const opened = next.name !== design?.name || next.source !== design?.source;
  const svgOpened = next.svg?.name !== design?.svg?.name;
  design = next;
  const program = design.program;
  // A highlighted editor line means nothing in another file.
  if (opened) preview.setHighlight(null);
  preview.setDesign(design, refit || opened);
  svgPreview.setSvg(design, refit || svgOpened);
  machinePanel.showDesign(design);
  updateHandles();
  syncStageMenu(design.settings);
  exportPanel.show(design);
  editor.setWarnings(program.warnings);
  if (design.revision !== programRevision && !editor.pending) loadProgramText();

  const label = document.getElementById("file-label");
  label.textContent = design.name ?? (design.svg ? `${design.svg.name} (not converted)` : "No program loaded — Open G-code or Open SVG");
  label.classList.toggle("loaded", Boolean(design.name));
  const badge = document.getElementById("source-badge");
  badge.hidden = !design.source;
  badge.textContent = design.source === "svg" ? (design.edited ? "converted from SVG, edited" : "converted from SVG") : "G-code file";
  badge.classList.toggle("edited", design.edited);
  document.getElementById("stale-note").hidden = !design.stale;
  document.getElementById("editor-convert").hidden = !(design.svg && (design.edited || design.stale || design.source !== "svg"));
  document.getElementById("editor-status").textContent = design.source
    ? `${program.line_count} lines, ${program.step_count} sent to the machine${program.warnings.length ? `, ${program.warnings.length} warning(s)` : ""}`
    : "No program";

  const summary = document.getElementById("summary");
  summary.hidden = !design.source;
  summary.textContent = program.summary;
  const warnings = [...(design.svg?.warnings ?? []), ...program.warnings.map((w) => `line ${w.line}: ${w.message}`)];
  const warningView = document.getElementById("warnings");
  warningView.hidden = !warnings.length;
  warningView.textContent = warnings.slice(0, MAX_LISTED_WARNINGS).map((w) => `⚠  ${w}`).join("\n")
    + (warnings.length > MAX_LISTED_WARNINGS ? `\n⚠  … ${warnings.length - MAX_LISTED_WARNINGS} more in the G-code tab` : "");
  for (const button of document.querySelectorAll('[data-command="export"]')) button.disabled = !program.step_count;
  for (const button of document.querySelectorAll('[data-command="convert"], #fit-svg')) button.disabled = !design.svg;
  for (const button of document.querySelectorAll('[data-command="export-svg"]')) button.disabled = !design.svg;
}

/** Show the resize handles when wanted and allowed (not while a job runs). */
function updateHandles() {
  const editable = document.getElementById("show-handles").checked && !jobRunning;
  preview.setBoxEditable(editable);
  svgPreview.setBoxEditable(editable);
}

/**
 * The design box was moved or resized on a preview: place the SVG there by
 * setting physical scale, bounding-box alignment and the offset.
 * @param {{box: number[], k: number}} change  new box [x0, y0, x1, y1] in mm and the scale factor applied
 */
async function applyPlacement({ box, k }) {
  if (!design?.svg?.placement) return;
  const scale = Math.abs(design.svg.placement.a) * k * PX_PER_MM;
  const changes = {
    scale_mode: "physical",
    align: "bbox",
    scale: Number(scale.toPrecision(8)),
    offset_x: Number(box[0].toFixed(4)),
    offset_y: Number(box[1].toFixed(4)),
  };
  const next = await attempt("PUT", "/api/settings", changes);
  if (!next) {
    preview.cancelWarp();
    svgPreview.cancelWarp();
    return;
  }
  showDesign(next);
  const [width, height] = [box[2] - box[0], box[3] - box[1]];
  showStatus(`SVG placed at X ${box[0].toFixed(3)} Y ${box[1].toFixed(3)} mm, ${width.toFixed(3)} × ${height.toFixed(3)} mm (scale ${changes.scale.toFixed(4)})`);
  await reconvertIfStale(next);
}

/**
 * After a placement change the user asked for (Fit SVG to stage, the resize
 * handles), make the G-code follow it. An unedited conversion is already
 * updated by the server; an edited program or an opened G-code file is only
 * marked out of date, so convert it here, asking first (see convert()).
 * @param {object} next  the design returned by the settings change
 */
async function reconvertIfStale(next) {
  if (next.stale) await convert();
}

async function reloadDesign() {
  showDesign(await attempt("GET", "/api/design"));
}

/** Fetch the program text into the editor. */
async function loadProgramText() {
  const revision = design.revision;
  const response = await fetch("/api/program");
  if (!response.ok || editor.pending) return;
  editor.setText(await response.text());
  programRevision = revision;
}

/** Send edited program text; the reply updates the preview. */
async function saveProgram(text) {
  try {
    const next = await request("PUT", "/api/program", text);
    programRevision = next.revision;
    showDesign(next);
  } catch (err) {
    showStatus(`Error: ${err.message}`, "error");
  }
}

/**
 * Upload a file from this computer and open it.
 * @param {File} file
 * @param {string|null} kind  "svg", "gcode", or null to decide by name and content
 */
async function openFile(file, kind = null) {
  if (!file) return;
  try {
    const query = `name=${encodeURIComponent(file.name)}${kind ? `&kind=${kind}` : ""}`;
    const next = await request("POST", `/api/design?${query}`, await file.text());
    showDesign(next, true);
  } catch (err) {
    messageBox("Cannot open file", err.message);
  }
}

function saveGcode() {
  if (!design?.program.step_count) {
    showStatus("Open an SVG design or a G-code file first");
    return;
  }
  window.location.href = "/api/program.gcode";
}

/** Convert the SVG, asking first if that would replace an edited program or an opened G-code file. */
async function convert() {
  if (!design?.svg) {
    showStatus("Open an SVG design first");
    return;
  }
  const replacing = design.program.step_count > 0 && (design.edited || design.source === "gcode");
  if (replacing && !(await confirmDialog("Convert to G-code",
    `Replace the current program${design.edited ? " and its hand edits" : ` (${design.name})`} with a conversion of ${design.svg.name}?`))) return;
  const next = await attempt("POST", "/api/convert");
  if (next) showDesign(next, true);
}

/** Select the stage size in the preview's stage menu, or Custom. */
function syncStageMenu(settings) {
  const menu = document.getElementById("stage-size");
  const value = `${settings.bed_width}x${settings.bed_height}`;
  menu.value = [...menu.options].some((o) => o.value === value) ? value : "custom";
}

/** Show or hide the G-code and SVG previews according to their toggles. */
function updatePreviewLayout() {
  const showGcode = document.getElementById("show-gcode").checked;
  const showSvg = document.getElementById("show-svg").checked;
  document.getElementById("gcode-frame").hidden = !showGcode;
  document.getElementById("svg-frame").hidden = !showSvg;
  remember("previews", { gcode: showGcode, svg: showSvg });
}

async function chooseProfile() {
  const names = (await attempt("GET", "/api/profiles")) ?? [];
  if (!names.length) {
    messageBox("Load machine profile", "No profiles found in the profiles/ directory.");
    return;
  }
  document.getElementById("profile-select").replaceChildren(...names.map((n) => new Option(n, n)));
  bootstrap.Modal.getOrCreateInstance("#profile-dialog").show();
}

function showGuide(section) {
  const dialog = document.getElementById("guide-dialog");
  bootstrap.Modal.getOrCreateInstance(dialog).show();
  dialog.addEventListener("shown.bs.modal", () => document.getElementById(section)?.scrollIntoView(), { once: true });
}

function showView(name) {
  bootstrap.Tab.getOrCreateInstance(document.getElementById(`view-${name}-tab`)).show();
}

const COMMANDS = {
  "open-file": () => openDialog.show(),
  "open-gcode": () => document.getElementById("gcode-input").click(),
  "open-svg": () => document.getElementById("svg-input").click(),
  convert,
  export: saveGcode,
  "export-svg": () => { window.location.href = "/api/design.svg"; },
  "show-files": () => bootstrap.Tab.getOrCreateInstance(document.getElementById("files-tab")).show(),
  "save-to-files": () => filesPanel.saveCurrent("program"),
  profile: chooseProfile,
  fit: () => { preview.fit(); svgPreview.fit(); },
  "show-preview": () => showView("preview"),
  "show-editor": () => showView("editor"),
  "toggle-camera": () => {
    const visible = !dockVisible("camera");
    setDockVisible("camera", visible);
    camera.setVisible(visible);
  },
  "toggle-log": () => setDockVisible("log", !dockVisible("log")),
  "jog-up": () => machinePanel.jog(0, 1, 0),
  "jog-down": () => machinePanel.jog(0, -1, 0),
  "jog-left": () => machinePanel.jog(-1, 0, 0),
  "jog-right": () => machinePanel.jog(1, 0, 0),
  "jog-z-up": () => machinePanel.jog(0, 0, 1),
  "jog-z-down": () => machinePanel.jog(0, 0, -1),
  "jog-cancel": () => machinePanel.jogCancel(),
  stop: () => attempt("POST", "/api/stop"),
  guide: () => showGuide("guide-quick"),
  shortcuts: () => showGuide("guide-keys"),
  about: () => bootstrap.Modal.getOrCreateInstance("#about-dialog").show(),
};

const SHORTCUTS = {
  "Ctrl+l": "open-file",
  "Ctrl+o": "open-gcode",
  "Ctrl+Shift+o": "open-svg",
  "Ctrl+e": "export",
  "Ctrl+0": "fit",
  "Alt+1": "show-preview",
  "Alt+2": "show-editor",
  ArrowUp: "jog-up",
  ArrowDown: "jog-down",
  ArrowLeft: "jog-left",
  ArrowRight: "jog-right",
  PageUp: "jog-z-up",
  PageDown: "jog-z-down",
  Escape: "jog-cancel",
  F1: "guide",
};

/** The shortcut name of a key event, e.g. "Ctrl+o", "Ctrl+Shift+o", "Alt+1" or "ArrowUp". */
function shortcutName(event) {
  let modifier = event.ctrlKey || event.metaKey ? "Ctrl+" : event.altKey ? "Alt+" : "";
  if (modifier && event.shiftKey) modifier += "Shift+";
  return modifier + (event.key.length === 1 ? event.key.toLowerCase() : event.key);
}

function bindCommands() {
  document.addEventListener("click", (event) => {
    const element = event.target.closest("[data-command]");
    if (element && !element.disabled) COMMANDS[element.dataset.command]?.();
  });
  document.addEventListener("keydown", (event) => {
    const command = SHORTCUTS[shortcutName(event)];
    if (!command) return;
    const isJog = command.startsWith("jog");
    if (isJog && (typingInField(event) || document.querySelector(".modal.show, .dropdown-menu.show"))) return;
    event.preventDefault();
    if (isJog && event.repeat) return;
    COMMANDS[command]();
  });

  for (const [id, kind] of [["gcode-input", "gcode"], ["svg-input", "svg"]]) {
    const input = document.getElementById(id);
    input.addEventListener("change", () => {
      openFile(input.files[0], kind);
      input.value = "";
    });
  }
  for (const id of ["show-gcode", "show-svg"]) document.getElementById(id).addEventListener("change", updatePreviewLayout);
  document.getElementById("show-handles").addEventListener("change", (event) => {
    remember("handles", event.target.checked);
    updateHandles();
  });
  preview.onPlacement = applyPlacement;
  svgPreview.onPlacement = applyPlacement;
  document.getElementById("stage-size").addEventListener("change", async (event) => {
    if (event.target.value === "custom") {
      bootstrap.Tab.getOrCreateInstance(document.querySelector('[data-bs-target="#tab-export"]')).show();
      document.getElementById("field-bed_width").focus();
      return;
    }
    const [width, height] = event.target.value.split("x").map(Number);
    const next = await attempt("PUT", "/api/settings", { bed_width: width, bed_height: height });
    if (next) showDesign(next, true);
  });
  document.getElementById("fit-svg").addEventListener("click", async () => {
    // Clear the offset too, so switching back to physical size does not reuse an old shift.
    const next = await attempt("PUT", "/api/settings", { scale_mode: "fit", offset_x: 0, offset_y: 0 });
    if (next) {
      showDesign(next, true);
      const [x0, y0, x1, y1] = next.svg?.placement?.bounds ?? [0, 0, 0, 0];
      showStatus(`SVG fitted to the stage: ${(x1 - x0).toFixed(3)} × ${(y1 - y0).toFixed(3)} mm at X ${x0.toFixed(3)} Y ${y0.toFixed(3)}`);
      await reconvertIfStale(next);
    }
  });
  const dropZone = document.getElementById("drop-zone");
  dropZone.addEventListener("dragover", (event) => {
    event.preventDefault();
    dropZone.classList.add("drag-over");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("drag-over"));
  dropZone.addEventListener("drop", (event) => {
    event.preventDefault();
    dropZone.classList.remove("drag-over");
    openFile(event.dataTransfer.files[0]);
  });

  document.getElementById("view-editor-tab").addEventListener("shown.bs.tab", () => editor.open());
  document.getElementById("view-preview-tab").addEventListener("shown.bs.tab", () => { preview.fit(); svgPreview.fit(); });

  document.getElementById("profile-load").addEventListener("click", async () => {
    const name = document.getElementById("profile-select").value;
    bootstrap.Modal.getOrCreateInstance("#profile-dialog").hide();
    const next = await attempt("POST", `/api/profiles/${encodeURIComponent(name)}`);
    if (next) {
      showDesign(next, true);
      showStatus(`Loaded profile ${name}`);
    }
  });

  const menubar = document.querySelector(".menubar");
  document.addEventListener("keydown", (e) => e.key === "Alt" && menubar.classList.add("alt-pressed"));
  document.addEventListener("keyup", (e) => e.key === "Alt" && menubar.classList.remove("alt-pressed"));
}

/** Fetch machine and piezo state and new log entries, then schedule the next poll. */
async function poll() {
  const link = document.getElementById("status-link");
  try {
    const state = await request("GET", `/api/state?log=${lastLogId}`);
    link.textContent = "Online";
    link.classList.add("online");
    for (const entry of state.log) {
      appendLog(entry);
      if (lastLogId > 0) document.getElementById("status-message").textContent = entry.text;
      lastLogId = Math.max(lastLogId, entry.id);
    }
    const machine = state.machine;
    const position = machinePanel.update(machine);
    preview.setHead(machine.connected && position ? position : null);
    svgPreview.setHead(machine.connected && position ? position : null);
    const running = Boolean(machine.job?.running);
    preview.setProgress(running ? machine.job.done : null);
    editor.setReadOnly(running);
    if (running !== jobRunning) {
      jobRunning = running;
      updateHandles();
    }
    machinePanel.updateAlignment(state.alignment);
    const marker = state.alignment && (state.alignment.offset_x || state.alignment.offset_y) ? state.alignment.marker : null;
    preview.setAlignmentMarker(marker);
    svgPreview.setAlignmentMarker(marker);
    piezoPanel.update(state.piezo);
    camera.update(state.camera);
    if (design && state.design_revision !== design.revision && !editor.pending) await reloadDesign();
  } catch {
    link.textContent = "Offline";
    link.classList.remove("online");
  }
  setTimeout(poll, document.visibilityState === "visible" ? POLL_MS : POLL_HIDDEN_MS);
}

initSplitters();
restoreDocks();
const previews = recall("previews", { gcode: true, svg: false });
document.getElementById("show-gcode").checked = previews.gcode;
document.getElementById("show-svg").checked = previews.svg;
document.getElementById("show-handles").checked = recall("handles", true);
updatePreviewLayout();
camera.setVisible(dockVisible("camera"));
bindCommands();
reloadDesign().then(poll);
