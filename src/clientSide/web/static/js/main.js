/**
 * Entry point: connects the panels, menus and keyboard shortcuts, and polls
 * the server for machine state, log entries and design changes.
 */

import { CameraDock } from "./camera-dock.js";
import { ExportPanel } from "./export-panel.js";
import { dockVisible, initSplitters, restoreDocks, setDockVisible } from "./layout.js";
import { MachinePanel } from "./machine-panel.js";
import { Preview } from "./preview.js";
import { appendLog, attempt, messageBox, request, showStatus, typingInField } from "./ui.js";

const POLL_MS = 250;
const POLL_HIDDEN_MS = 2000;

let design = null;
let lastLogId = 0;

const preview = new Preview(document.getElementById("preview"));
const exportPanel = new ExportPanel(showDesign, (group) => preview.colorOf(group));
const machinePanel = new MachinePanel(() => design);
const camera = new CameraDock();

/**
 * Display a design returned by the API in the preview, the Export tab and the header.
 * @param {object|null} next
 * @param {boolean} refit  zoom the preview to the bed
 */
function showDesign(next, refit = false) {
  if (!next) return;
  const opened = next.name !== design?.name;
  design = next;
  preview.setDesign(design, refit || opened);
  exportPanel.show(design);

  const label = document.getElementById("file-label");
  label.textContent = design.name ?? "No design loaded — File › Open SVG…";
  label.classList.toggle("loaded", Boolean(design.name));
  const summary = document.getElementById("summary");
  summary.hidden = !design.name;
  summary.textContent = design.error ? `Cannot build job: ${design.error}` : design.job?.summary ?? "";
  const warnings = document.getElementById("warnings");
  warnings.hidden = !design.job?.warnings.length;
  warnings.textContent = (design.job?.warnings ?? []).map((w) => `⚠  ${w}`).join("\n");
  const exportable = Boolean(design.job?.toolpaths.length);
  for (const button of document.querySelectorAll('[data-command="export"]')) button.disabled = !exportable;
}

async function reloadDesign() {
  showDesign(await attempt("GET", "/api/design"));
}

async function openFile(file) {
  if (!file) return;
  try {
    const next = await request("POST", `/api/design?name=${encodeURIComponent(file.name)}`, await file.text());
    showDesign(next, true);
    showStatus(`Opened ${file.name}`);
  } catch (err) {
    messageBox("Cannot open design", err.message);
  }
}

function exportGcode() {
  if (!design?.job?.toolpaths.length) {
    showStatus("Open an SVG design first");
    return;
  }
  window.location.href = "/api/design.gcode";
  showStatus(`Exported ${design.name.replace(/\.svg$/i, "")}.gcode — ${design.job.summary}`);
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

const COMMANDS = {
  open: () => document.getElementById("file-input").click(),
  export: exportGcode,
  profile: chooseProfile,
  fit: () => preview.fit(),
  "toggle-camera": () => {
    const visible = !dockVisible("camera");
    setDockVisible("camera", visible);
    camera.setVisible(visible);
  },
  "toggle-log": () => setDockVisible("log", !dockVisible("log")),
  "jog-up": () => machinePanel.jog(0, 1),
  "jog-down": () => machinePanel.jog(0, -1),
  "jog-left": () => machinePanel.jog(-1, 0),
  "jog-right": () => machinePanel.jog(1, 0),
  "jog-cancel": () => machinePanel.jogCancel(),
  guide: () => showGuide("guide-quick"),
  shortcuts: () => showGuide("guide-keys"),
  about: () => bootstrap.Modal.getOrCreateInstance("#about-dialog").show(),
};

const SHORTCUTS = {
  "Ctrl+o": "open",
  "Ctrl+e": "export",
  "Ctrl+0": "fit",
  "Ctrl+ArrowUp": "jog-up",
  "Ctrl+ArrowDown": "jog-down",
  "Ctrl+ArrowLeft": "jog-left",
  "Ctrl+ArrowRight": "jog-right",
  Escape: "jog-cancel",
  F1: "guide",
};

function bindCommands() {
  document.addEventListener("click", (event) => {
    const element = event.target.closest("[data-command]");
    if (element && !element.disabled) COMMANDS[element.dataset.command]?.();
  });
  document.addEventListener("keydown", (event) => {
    const key = `${event.ctrlKey || event.metaKey ? "Ctrl+" : ""}${event.key.length === 1 ? event.key.toLowerCase() : event.key}`;
    const command = SHORTCUTS[key];
    if (!command) return;
    const isJog = command.startsWith("jog");
    if (isJog && (typingInField(event) || document.querySelector(".modal.show"))) return;
    event.preventDefault();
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

/** Fetch machine state and new log entries, then schedule the next poll. */
async function poll() {
  const link = document.getElementById("status-link");
  try {
    const state = await request("GET", `/api/state?log=${lastLogId}`);
    link.textContent = "Online";
    link.classList.add("online");
    for (const entry of state.log) {
      appendLog(entry);
      if (entry.id > lastLogId && lastLogId > 0) document.getElementById("status-message").textContent = entry.text;
      lastLogId = Math.max(lastLogId, entry.id);
    }
    const position = machinePanel.update(state.machine);
    preview.setHead(state.machine.connected && position ? position : null);
    camera.update(state.camera);
    if (design && state.design_revision !== design.revision) await reloadDesign();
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
