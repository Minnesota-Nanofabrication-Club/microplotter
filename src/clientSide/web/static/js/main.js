/**
 * Entry point: connects the panels, the editor, menus and keyboard
 * shortcuts, and polls the server for machine state, log entries and changes
 * made from other browsers.
 */

import { CameraDock } from "./camera-dock.js";
import { ExportPanel } from "./export-panel.js";
import { GcodeEditor } from "./gcode-editor.js";
import { dockVisible, initSplitters, restoreDocks, setDockVisible } from "./layout.js";
import { MachinePanel } from "./machine-panel.js";
import { PiezoPanel } from "./piezo-panel.js";
import { Preview } from "./preview.js";
import { appendLog, attempt, confirmDialog, messageBox, request, showStatus, typingInField } from "./ui.js";

const POLL_MS = 250;
const POLL_HIDDEN_MS = 2000;
const MAX_LISTED_WARNINGS = 5;

let design = null;
let lastLogId = 0;
let programRevision = -1;

const preview = new Preview(document.getElementById("preview"));
const editor = new GcodeEditor(document.getElementById("editor"), saveProgram, (line) => preview.setHighlight(line));
const exportPanel = new ExportPanel(showDesign, (group) => preview.colorOf(group));
const machinePanel = new MachinePanel(() => design);
const piezoPanel = new PiezoPanel();
const camera = new CameraDock();

/**
 * Display a design returned by the API: preview, editor warnings, Export tab and header.
 * @param {object|null} next
 * @param {boolean} refit  zoom the preview to fit
 */
function showDesign(next, refit = false) {
  if (!next) return;
  const opened = next.name !== design?.name || next.source !== design?.source;
  design = next;
  const program = design.program;
  preview.setDesign(design, refit || opened);
  exportPanel.show(design);
  editor.setWarnings(program.warnings);
  if (design.revision !== programRevision && !editor.pending) loadProgramText();

  const label = document.getElementById("file-label");
  label.textContent = design.name ?? "No program loaded — File › Open…";
  label.classList.toggle("loaded", Boolean(design.name));
  const badge = document.getElementById("source-badge");
  badge.hidden = !design.source;
  badge.textContent = design.source === "svg" ? (design.edited ? "SVG → G-code, edited" : "SVG → G-code") : "G-code file";
  badge.classList.toggle("edited", design.edited);
  document.getElementById("editor-regenerate").hidden = !(design.source === "svg" && design.edited);
  document.getElementById("editor-status").textContent = design.source
    ? `${program.line_count} lines, ${program.step_count} sent to the machine${program.warnings.length ? `, ${program.warnings.length} warning(s)` : ""}`
    : "No program";

  const summary = document.getElementById("summary");
  summary.hidden = !design.source;
  summary.textContent = design.error ? `Cannot convert the SVG: ${design.error}` : program.summary;
  const warnings = [...design.svg_warnings, ...program.warnings.map((w) => `line ${w.line}: ${w.message}`)];
  const warningView = document.getElementById("warnings");
  warningView.hidden = !warnings.length;
  warningView.textContent = warnings.slice(0, MAX_LISTED_WARNINGS).map((w) => `⚠  ${w}`).join("\n")
    + (warnings.length > MAX_LISTED_WARNINGS ? `\n⚠  … ${warnings.length - MAX_LISTED_WARNINGS} more in the G-code tab` : "");
  for (const button of document.querySelectorAll('[data-command="export"]')) button.disabled = !program.step_count;
  for (const button of document.querySelectorAll('[data-command="regenerate"]')) button.disabled = design.source !== "svg";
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

async function openFile(file) {
  if (!file) return;
  try {
    const next = await request("POST", `/api/design?name=${encodeURIComponent(file.name)}`, await file.text());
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

async function regenerate() {
  if (design?.source !== "svg") return;
  if (design.edited && !(await confirmDialog("Regenerate G-code",
    "Rebuild the G-code from the SVG and the Export settings? The hand edits made in the G-code tab are discarded."))) return;
  const next = await attempt("POST", "/api/program/regenerate");
  if (next) showDesign(next);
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
  open: () => document.getElementById("file-input").click(),
  export: saveGcode,
  regenerate,
  profile: chooseProfile,
  fit: () => preview.fit(),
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
  stop: () => attempt("POST", "/api/action/stop"),
  guide: () => showGuide("guide-quick"),
  shortcuts: () => showGuide("guide-keys"),
  about: () => bootstrap.Modal.getOrCreateInstance("#about-dialog").show(),
};

const SHORTCUTS = {
  "Ctrl+o": "open",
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

/** The shortcut name of a key event, e.g. "Ctrl+o", "Alt+1" or "ArrowUp". */
function shortcutName(event) {
  const modifier = event.ctrlKey || event.metaKey ? "Ctrl+" : event.altKey ? "Alt+" : "";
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

  const fileInput = document.getElementById("file-input");
  fileInput.addEventListener("change", () => {
    openFile(fileInput.files[0]);
    fileInput.value = "";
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
  document.getElementById("view-preview-tab").addEventListener("shown.bs.tab", () => preview.fit());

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
    const running = Boolean(machine.job?.running);
    preview.setProgress(running ? machine.job.done : null);
    editor.setReadOnly(running);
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
camera.setVisible(dockVisible("camera"));
bindCommands();
reloadDesign().then(poll);
