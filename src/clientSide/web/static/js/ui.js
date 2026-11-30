/**
 * Shared helpers: API requests, the status bar and log, dialogs, and
 * settings remembered in the browser.
 */

const statusMessage = document.getElementById("status-message");
const logView = document.getElementById("log");
const MAX_LOG_LINES = 5000;

/**
 * Send a request to the JSON API and return the decoded response.
 * Throws an Error carrying the server's message for non-2xx responses.
 * @param {string} method
 * @param {string} path  e.g. "/api/design"
 * @param {object|string|undefined} body  objects are sent as JSON, strings as-is
 */
export async function request(method, path, body) {
  const options = { method, headers: {} };
  if (typeof body === "string") {
    options.body = body;
    options.headers["Content-Type"] = "text/plain; charset=utf-8";
  } else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, options);
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!response.ok) {
    throw new Error((data && data.error) || `${response.status} ${response.statusText}`);
  }
  return data;
}

/**
 * Like request(), but reports failures in the status bar and log instead of throwing.
 * Returns null on failure.
 */
export async function attempt(method, path, body) {
  try {
    return await request(method, path, body);
  } catch (err) {
    showStatus(`Error: ${err.message}`, "error");
    return null;
  }
}

/**
 * Show a message in the status bar and append it to the log, as the desktop app does.
 * @param {string} text
 * @param {string} level  info, warn, error, command or machine
 */
export function showStatus(text, level = "info") {
  statusMessage.textContent = text;
  appendLog({ t: Date.now() / 1000, level, text });
}

/** Append one entry ({t, level, text}) to the log dock, keeping it scrolled to the end if it was. */
export function appendLog(entry) {
  const atEnd = logView.scrollHeight - logView.scrollTop - logView.clientHeight < 30;
  const line = document.createElement("div");
  line.className = `log-${entry.level}`;
  line.textContent = `${new Date(entry.t * 1000).toLocaleTimeString()}  ${entry.text}`;
  logView.append(line);
  while (logView.childElementCount > MAX_LOG_LINES) logView.firstElementChild.remove();
  if (atEnd) logView.scrollTop = logView.scrollHeight;
}

/** Show a message box with a title and plain-text body. */
export function messageBox(title, text) {
  document.getElementById("message-title").textContent = title;
  document.getElementById("message-body").textContent = text;
  bootstrap.Modal.getOrCreateInstance("#message-dialog").show();
}

/**
 * Ask a yes/no question in the confirmation dialog.
 * @returns {Promise<boolean>} true if Yes was clicked
 */
export function confirmDialog(title, text) {
  const dialog = document.getElementById("confirm-dialog");
  document.getElementById("confirm-title").textContent = title;
  document.getElementById("confirm-body").textContent = text;
  const modal = bootstrap.Modal.getOrCreateInstance(dialog);
  return new Promise((resolve) => {
    let answer = false;
    const yes = document.getElementById("confirm-yes");
    const onYes = () => { answer = true; modal.hide(); };
    yes.addEventListener("click", onYes, { once: true });
    dialog.addEventListener("hidden.bs.modal", () => {
      yes.removeEventListener("click", onYes);
      resolve(answer);
    }, { once: true });
    modal.show();
  });
}

/** Read a value saved in this browser with remember(), or the fallback. */
export function recall(key, fallback) {
  try {
    const value = localStorage.getItem(`microplotter.${key}`);
    return value === null ? fallback : JSON.parse(value);
  } catch {
    return fallback;
  }
}

/** Save a value in this browser (per-user preferences such as jog step and dock sizes). */
export function remember(key, value) {
  localStorage.setItem(`microplotter.${key}`, JSON.stringify(value));
}

/** Format a number for a numeric input according to its data-decimals attribute. */
export function formatNumber(input, value) {
  const decimals = Number(input.dataset.decimals ?? 3);
  return value === null || value === undefined || value === "" ? "" : Number(value).toFixed(decimals);
}

/** True when keyboard focus is in a text field, where shortcuts must not fire. */
export function typingInField(event) {
  const target = event.target;
  if (!(target instanceof HTMLElement)) return false;
  if (target instanceof HTMLInputElement) return !["checkbox", "radio", "button", "submit"].includes(target.type);
  return Boolean(target.closest("textarea, select, [contenteditable]"));
}

/**
 * Ask for a line of text in the prompt dialog.
 * @returns {Promise<string|null>} the trimmed text, or null if cancelled
 */
export function promptDialog(title, label, value = "") {
  const dialog = document.getElementById("prompt-dialog");
  const form = document.getElementById("prompt-form");
  const input = document.getElementById("prompt-input");
  document.getElementById("prompt-title").textContent = title;
  document.getElementById("prompt-label").textContent = label;
  input.value = value;
  const modal = bootstrap.Modal.getOrCreateInstance(dialog);
  return new Promise((resolve) => {
    let answer = null;
    const submit = (event) => {
      event.preventDefault();
      answer = input.value.trim() || null;
      modal.hide();
    };
    form.addEventListener("submit", submit);
    dialog.addEventListener("shown.bs.modal", () => input.select(), { once: true });
    dialog.addEventListener("hidden.bs.modal", () => {
      form.removeEventListener("submit", submit);
      resolve(answer);
    }, { once: true });
    modal.show();
  });
}
