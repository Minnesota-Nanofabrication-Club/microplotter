/**
 * Window layout: resizable panels (splitters) and dock visibility, both
 * remembered in this browser.
 */

import { recall, remember } from "./ui.js";

const app = document.getElementById("app");

/** Size limits in pixels for each resizable panel, keyed by the splitter's data-resize value. */
const LIMITS = {
  tabs: { variable: "--tabs-width", min: 300, max: 700 },
  camera: { variable: "--camera-width", min: 260, max: 900 },
  log: { variable: "--log-height", min: 60, max: 500 },
};

/** Restore saved panel sizes and make every .splitter draggable. */
export function initSplitters() {
  for (const [name, limit] of Object.entries(LIMITS)) {
    const saved = recall(`size.${name}`, null);
    if (saved) app.style.setProperty(limit.variable, `${saved}px`);
  }
  for (const splitter of document.querySelectorAll(".splitter[data-resize]")) {
    const limit = LIMITS[splitter.dataset.resize];
    const vertical = splitter.classList.contains("splitter-v");
    splitter.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      splitter.setPointerCapture(event.pointerId);
      splitter.classList.add("dragging");
      const start = vertical ? event.clientX : event.clientY;
      const initial = parseFloat(getComputedStyle(app).getPropertyValue(limit.variable));
      const move = (e) => {
        // The panel sits after the splitter, so dragging towards it makes it smaller.
        const delta = start - (vertical ? e.clientX : e.clientY);
        const size = Math.min(limit.max, Math.max(limit.min, initial + delta));
        app.style.setProperty(limit.variable, `${size}px`);
      };
      const up = () => {
        splitter.classList.remove("dragging");
        splitter.removeEventListener("pointermove", move);
        remember(`size.${splitter.dataset.resize}`, parseFloat(getComputedStyle(app).getPropertyValue(limit.variable)));
      };
      splitter.addEventListener("pointermove", move);
      splitter.addEventListener("pointerup", up, { once: true });
    });
  }
}

/** Whether a dock ("camera" or "log") is shown. */
export function dockVisible(name) {
  return !app.classList.contains(`hide-${name}`);
}

/**
 * Show or hide a dock and tick its View menu entry.
 * @param {string} name  "camera" or "log"
 * @param {boolean} visible
 */
export function setDockVisible(name, visible) {
  app.classList.toggle(`hide-${name}`, !visible);
  document.querySelector(`[data-command="toggle-${name}"].menu-entry`).classList.toggle("checked", visible);
  remember(`dock.${name}`, visible);
}

/** Restore dock visibility saved in this browser (both docks are shown by default). */
export function restoreDocks() {
  for (const name of ["camera", "log"]) setDockVisible(name, recall(`dock.${name}`, true));
}
