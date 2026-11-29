// Microplotter web UI. No build step: plain ES module served by the Pi.
// State lives on the server; this page renders it and sends actions.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

const ui = {
  connected: false, busy: false, jobRunning: false,
  status: { state: "disconnected", wpos: null },
  design: null,       // /api/job payload
  camera: null,
  logUnread: 0,
};

// ------------------------------------------------------------------ helpers
async function api(method, path, body, raw = false) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    if (raw) opts.body = body;
    else { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
  }
  const res = await fetch(path, opts);
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const msg = (data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : `${res.status} ${res.statusText}`;
    toast(msg, true);
    throw new Error(msg);
  }
  return data;
}

let toastTimer;
function toast(text, error = false) {
  const t = $("#toast");
  t.textContent = text;
  t.className = "toast" + (error ? " error" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), error ? 5000 : 2500);
}

const fmt = (v) => (v == null ? "—" : v.toFixed(3));
const store = {
  get: (k, d) => { try { const v = localStorage.getItem("mp." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set: (k, v) => localStorage.setItem("mp." + k, JSON.stringify(v)),
};

// ------------------------------------------------------------------ tabs
$$(".tab").forEach((tab) => tab.addEventListener("click", () => selectTab(tab.dataset.tab)));
function selectTab(name) {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $$(".pane").forEach((p) => (p.hidden = p.id !== "tab-" + name));
  store.set("tab", name);
  if (name === "log") { ui.logUnread = 0; renderLogCount(); scrollLog(); }
}
selectTab(["export", "machine", "log"].includes(location.hash.slice(1)) ? location.hash.slice(1) : store.get("tab", "export"));

// ------------------------------------------------------------------ websocket
function connectSocket() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => $("#link").classList.add("up");
  ws.onclose = () => { $("#link").classList.remove("up"); setTimeout(connectSocket, 1500); };
  ws.onmessage = (ev) => handleEvent(JSON.parse(ev.data));
}

function handleEvent({ type, data }) {
  switch (type) {
    case "snapshot": {
      const m = data.machine;
      ui.connected = m.connected; ui.busy = m.busy;
      ui.jobRunning = !!(m.job && m.job.running);
      setConnectionInfo(m.connected, m.info, m.connection);
      setStatus(m.status);
      if (m.job) setProgress(m.job.done, m.job.total);
      $("#log").replaceChildren(); m.log.forEach((e) => addLog(e, false)); scrollLog();
      setCamera(data.camera);
      refreshDesign();
      break;
    }
    case "status": setStatus(data); break;
    case "busy": ui.busy = data; updateEnabled(); break;
    case "connection": ui.connected = data.connected; setConnectionInfo(data.connected, data.info, data.connection); break;
    case "log": addLog(data, true); break;
    case "progress": setProgress(data.done, data.total); break;
    case "job":
      ui.jobRunning = data.running;
      setProgress(data.done, data.total);
      if (!data.running && data.result) toast(`Job ${data.result}`, data.result !== "complete");
      updateEnabled();
      break;
    case "design": refreshDesign(); break;
  }
}

// ------------------------------------------------------------------ machine status
function setStatus(st) {
  ui.status = st;
  const badge = $("#state-badge");
  badge.dataset.state = st.state;
  badge.textContent = st.detail && st.state !== "disconnected" ? st.detail : st.state;
  const p = st.wpos || st.mpos;
  $("#dro-x").textContent = fmt(p ? p[0] : null);
  $("#dro-y").textContent = fmt(p ? p[1] : null);
  preview.draw();
  updateEnabled();
}

function setConnectionInfo(connected, info, conn) {
  $("#connect-btn").textContent = connected ? "Disconnect" : "Connect";
  $("#connect-btn").classList.toggle("primary", !connected);
  $("#machine-info").textContent = connected ? info : "";
  if (conn && conn.kind && !connected) { /* keep last choice in the form */ }
  updateEnabled();
}

function setProgress(done, total) {
  const pct = total ? Math.round((100 * done) / total) : 0;
  $("#progress-bar").style.width = pct + "%";
  $("#progress-text").textContent = total ? `${done}/${total} lines  ${pct}%` : "";
}

function updateEnabled() {
  const idle = ui.connected && !ui.busy;
  $$("[data-needs=idle]").forEach((el) => (el.disabled = !idle));
  $$("[data-needs=connected]").forEach((el) => (el.disabled = !ui.connected));
  $$(".pad button[data-jog]").forEach((b) => (b.disabled = !idle));
  $("#jog-stop").disabled = !ui.connected || ui.jobRunning;
  $("#run-btn").disabled = !idle || !(ui.design && ui.design.job && ui.design.job.paths);
  $("#connect-btn").disabled = ui.busy && !ui.connected;
  ["#kind", "#port", "#baud", "#duet-host", "#duet-pass", "#ports-refresh"].forEach((s) => ($(s).disabled = ui.connected));
}

// ------------------------------------------------------------------ connection form
const kindSel = $("#kind");
function showKind() {
  $(".grbl-only").hidden = kindSel.value !== "grbl";
  $(".duet-only").hidden = kindSel.value !== "duet";
}
kindSel.value = store.get("kind", "grbl");
$("#baud").value = store.get("baud", "115200");
$("#duet-host").value = store.get("duetHost", "");
kindSel.addEventListener("change", () => { store.set("kind", kindSel.value); showKind(); });
showKind();

async function refreshPorts() {
  const ports = await api("GET", "/api/ports");
  const sel = $("#port");
  const want = store.get("port", ports[0] && ports[0].device);
  sel.replaceChildren(...ports.map((p) => new Option(`${p.device}${p.description ? " — " + p.description : ""}`, p.device)));
  if (ports.some((p) => p.device === want)) sel.value = want;
}
$("#ports-refresh").addEventListener("click", refreshPorts);

$("#connect-btn").addEventListener("click", async () => {
  if (ui.connected) return api("POST", "/api/disconnect");
  const kind = kindSel.value;
  let body;
  if (kind === "grbl") {
    body = { kind, port: $("#port").value, baud: parseInt($("#baud").value, 10) };
    store.set("port", body.port); store.set("baud", $("#baud").value);
  } else {
    body = { kind, host: $("#duet-host").value.trim(), password: $("#duet-pass").value };
    store.set("duetHost", body.host);
  }
  $("#state-badge").textContent = "connecting…";
  await api("POST", "/api/connect", body);
});

// ------------------------------------------------------------------ job + actions
$$("[data-action]").forEach((b) => b.addEventListener("click", () => api("POST", `/api/action/${b.dataset.action}`)));
$("#stop-btn").addEventListener("click", () => api("POST", "/api/action/stop"));
$("#run-btn").addEventListener("click", async () => {
  const d = ui.design;
  if (!d || !d.job) return;
  let text = `Plot ${d.name}?\n\n${d.job.summary}`;
  if (d.job.warnings.length) text += "\n\nWarnings:\n• " + d.job.warnings.join("\n• ");
  text += "\n\nThe job starts from the current work zero (X0 Y0).";
  if (confirm(text)) await api("POST", "/api/job/run");
});

$("#console").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const input = $("#console-input");
  const line = input.value.trim();
  if (!line) return;
  await api("POST", "/api/command", { line });
  input.value = "";
});

// ------------------------------------------------------------------ jog
const PRESETS = [0.01, 0.1, 1, 10];
const stepInput = $("#jog-step"), feedInput = $("#jog-feed");
stepInput.value = store.get("jogStep", 1);
feedInput.value = store.get("jogFeed", 500);
$("#jog-presets").replaceChildren(...PRESETS.map((mm) => {
  const b = document.createElement("button");
  b.type = "button"; b.textContent = mm; b.dataset.mm = mm;
  b.addEventListener("click", () => { stepInput.value = mm; stepChanged(); });
  return b;
}));
function stepChanged() {
  store.set("jogStep", parseFloat(stepInput.value));
  $$("#jog-presets button").forEach((b) => b.classList.toggle("on", parseFloat(b.dataset.mm) === parseFloat(stepInput.value)));
}
stepInput.addEventListener("change", stepChanged);
feedInput.addEventListener("change", () => store.set("jogFeed", parseFloat(feedInput.value)));
stepChanged();

function jog(dx, dy, mult = 1) {
  if (!ui.connected || ui.busy) return;
  const step = parseFloat(stepInput.value) * mult;
  api("POST", "/api/jog", { dx: dx * step, dy: dy * step, feed: parseFloat(feedInput.value) });
}
$$(".pad button[data-jog]").forEach((b) => b.addEventListener("click", (ev) => {
  const [dx, dy] = b.dataset.jog.split(",").map(Number);
  jog(dx, dy, ev.shiftKey ? 10 : 1);
}));
$("#jog-stop").addEventListener("click", () => api("POST", "/api/action/jog_cancel"));

const KEYS = { ArrowUp: [0, 1], ArrowDown: [0, -1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
document.addEventListener("keydown", (ev) => {
  const t = ev.target;
  if (t.closest && t.closest("input, textarea, select")) return;
  if (KEYS[ev.key]) { ev.preventDefault(); jog(...KEYS[ev.key], ev.shiftKey ? 10 : 1); }
  else if (ev.key === "Escape" && ui.connected) api("POST", "/api/action/jog_cancel");
});

// ------------------------------------------------------------------ log
function addLog(entry, live) {
  const li = document.createElement("li");
  li.className = entry.level;
  const time = document.createElement("time");
  time.textContent = new Date(entry.t * 1000).toLocaleTimeString();
  li.append(time, entry.text);
  const log = $("#log");
  const atBottom = log.parentElement.scrollHeight - log.parentElement.scrollTop - log.parentElement.clientHeight < 40;
  log.append(li);
  while (log.children.length > 500) log.firstChild.remove();
  if (live) {
    if ($("#tab-log").hidden && entry.level === "error") { ui.logUnread++; renderLogCount(); }
    if (entry.level === "error") toast(entry.text, true);
    if (atBottom) scrollLog();
  }
}
function scrollLog() { const p = $("#tab-log"); p.scrollTop = p.scrollHeight; }
function renderLogCount() { const c = $("#log-count"); c.hidden = !ui.logUnread; c.textContent = ui.logUnread; }
$("#log-clear").addEventListener("click", () => $("#log").replaceChildren());

// ------------------------------------------------------------------ design + settings
const form = $("#settings");
const field = (name) => form.elements.namedItem(name);

async function refreshDesign() {
  ui.design = await api("GET", "/api/job");
  renderDesign();
}

function renderDesign() {
  const d = ui.design;
  const chip = $("#design-chip");
  chip.textContent = d.name || "No design loaded";
  chip.classList.toggle("empty", !d.name);
  $("#drop-hint").hidden = !!d.name;
  fillSettings(d.settings);
  renderGroups(d);
  $("#summary").textContent = d.error ? `Cannot build job: ${d.error}` : (d.job ? d.job.summary : "");
  const w = $("#warnings");
  w.hidden = !(d.job && d.job.warnings.length);
  w.textContent = d.job ? d.job.warnings.map((x) => "⚠  " + x).join("\n") : "";
  $("#download").classList.toggle("disabled", !(d.job && d.job.paths));
  preview.setJob(d);
  updateEnabled();
}

function fillSettings(s) {
  for (const [k, v] of Object.entries(s)) {
    const el = field(k);
    if (!el || el === document.activeElement) continue;
    if (el.type === "checkbox") el.checked = !!v;
    else el.value = v ?? "";
  }
  const rapid = s.travel_rate == null;
  $("#rapid").checked = rapid;
  field("travel_rate").disabled = rapid;
  if (rapid && field("travel_rate").value === "") field("travel_rate").value = 1000;
  const preset = `${s.tool_on}|${s.tool_off}`;
  const sel = $("#piezo-preset");
  sel.value = [...sel.options].some((o) => o.value === preset) ? preset : "custom";
  field("align").disabled = s.scale_mode !== "physical";
  field("scale").disabled = s.scale_mode !== "physical";
  field("margin").disabled = s.scale_mode !== "fit";
}

function renderGroups(d) {
  const box = $("#groups");
  if (!d.groups.length) { box.replaceChildren(Object.assign(document.createElement("span"), { className: "muted", textContent: "Load a design to choose layers" })); return; }
  const include = d.settings.include;
  const colors = (d.job && d.job.colors) || {};
  box.replaceChildren(...d.groups.map((g) => {
    const label = document.createElement("label");
    const cb = Object.assign(document.createElement("input"), { type: "checkbox", checked: !include.length || include.includes(g) });
    cb.dataset.group = g;
    cb.addEventListener("change", () => {
      const chosen = $$("#groups input").filter((c) => c.checked).map((c) => c.dataset.group);
      if (!chosen.length) { cb.checked = true; toast("Keep at least one group"); return; }
      saveSettings({ include: chosen.length === d.groups.length ? [] : chosen });
    });
    const sw = Object.assign(document.createElement("span"), { className: "swatch" });
    sw.style.background = colors[g] || (g.startsWith("#") ? g : "transparent");
    label.append(cb, sw, g);
    return label;
  }));
}

let saveTimer, pending = {};
function saveSettings(changes, delay = 0) {
  Object.assign(pending, changes);
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    const body = pending; pending = {};
    try { ui.design = await api("PUT", "/api/settings", body); }
    catch { ui.design = await api("GET", "/api/job"); }
    renderDesign();
  }, delay);
}

form.addEventListener("change", (ev) => {
  const el = ev.target;
  if (!el.name) return;
  let v;
  if (el.type === "checkbox") v = el.checked;
  else if (el.type === "number") { v = el.value === "" ? null : Number(el.value); if (el.name === "decimals" && v != null) v = Math.round(v); }
  else v = el.value;
  if (v === null && el.name !== "travel_rate") return;
  saveSettings({ [el.name]: v });
});
form.addEventListener("submit", (ev) => ev.preventDefault());
$("#rapid").addEventListener("change", (ev) => {
  field("travel_rate").disabled = ev.target.checked;
  saveSettings({ travel_rate: ev.target.checked ? null : Number(field("travel_rate").value || 1000) });
});
$("#piezo-preset").addEventListener("change", (ev) => {
  if (ev.target.value === "custom") { field("tool_on").focus(); return; }
  const [on, off] = ev.target.value.split("|");
  saveSettings({ tool_on: on, tool_off: off });
});

async function loadProfiles() {
  const names = await api("GET", "/api/profiles");
  $("#profile").replaceChildren(...names.map((n) => new Option(n, n)));
  $("#profile-load").disabled = !names.length;
}
$("#profile-load").addEventListener("click", async () => {
  ui.design = await api("POST", `/api/profiles/${encodeURIComponent($("#profile").value)}`);
  renderDesign();
  toast("Profile loaded");
});

async function uploadSvg(file) {
  if (!file) return;
  ui.design = await api("POST", `/api/design?name=${encodeURIComponent(file.name)}`, await file.text(), true);
  renderDesign();
  preview.fit();
  toast(`Loaded ${file.name}`);
}
$("#file-input").addEventListener("change", (ev) => { uploadSvg(ev.target.files[0]); ev.target.value = ""; });
const drop = $("#drop-zone");
drop.addEventListener("dragover", (ev) => { ev.preventDefault(); drop.classList.add("drag"); });
drop.addEventListener("dragleave", () => drop.classList.remove("drag"));
drop.addEventListener("drop", (ev) => { ev.preventDefault(); drop.classList.remove("drag"); uploadSvg(ev.dataTransfer.files[0]); });

// ------------------------------------------------------------------ preview
const preview = (() => {
  const canvas = $("#preview");
  const ctx = canvas.getContext("2d");
  let job = null, bed = [100, 100];
  let view = null; // {scale px/mm, ox, oy}: screen = (ox + x*s, oy - y*s)
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  function size() {
    const r = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(r.width * dpr));
    canvas.height = Math.max(1, Math.round(r.height * dpr));
    return { w: r.width, h: r.height, dpr };
  }

  function fit() {
    const r = canvas.getBoundingClientRect();
    const pad = 24;
    const s = Math.min((r.width - 2 * pad) / bed[0], (r.height - 2 * pad) / bed[1]);
    view = { s, ox: (r.width - bed[0] * s) / 2, oy: (r.height + bed[1] * s) / 2 };
    draw();
  }

  function setJob(d) {
    const newBed = d.bed;
    const bedChanged = newBed[0] !== bed[0] || newBed[1] !== bed[1];
    bed = newBed;
    job = d.job;
    if (!view || bedChanged) fit(); else draw();
  }

  function draw() {
    if (!view) return;
    const { w, h, dpr } = size();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const { s, ox, oy } = view;
    const X = (x) => ox + x * s, Y = (y) => oy - y * s;

    // bed + grid
    ctx.fillStyle = css("--bed");
    ctx.fillRect(X(0), Y(bed[1]), bed[0] * s, bed[1] * s);
    const minor = s * 1 >= 6 ? 1 : s * 5 >= 6 ? 5 : 10;
    const major = minor === 1 ? 10 : minor === 5 ? 50 : 100;
    for (const [stepMm, color] of [[minor, css("--grid")], [major, css("--grid-major")]]) {
      ctx.strokeStyle = color; ctx.lineWidth = 1; ctx.beginPath();
      for (let x = 0; x <= bed[0] + 1e-9; x += stepMm) { ctx.moveTo(Math.round(X(x)) + 0.5, Y(0)); ctx.lineTo(Math.round(X(x)) + 0.5, Y(bed[1])); }
      for (let y = 0; y <= bed[1] + 1e-9; y += stepMm) { ctx.moveTo(X(0), Math.round(Y(y)) + 0.5); ctx.lineTo(X(bed[0]), Math.round(Y(y)) + 0.5); }
      ctx.stroke();
    }
    ctx.strokeStyle = css("--muted"); ctx.strokeRect(X(0), Y(bed[1]), bed[0] * s, bed[1] * s);

    // origin axes
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#dc2626"; ctx.beginPath(); ctx.moveTo(X(0), Y(0)); ctx.lineTo(X(0) + 28, Y(0)); ctx.stroke();
    ctx.strokeStyle = "#16a34a"; ctx.beginPath(); ctx.moveTo(X(0), Y(0)); ctx.lineTo(X(0), Y(0) - 28); ctx.stroke();
    ctx.fillStyle = css("--muted"); ctx.font = "11px system-ui";
    ctx.fillText(`${bed[0]} × ${bed[1]} mm`, X(0), Y(bed[1]) - 6);

    if (job && job.toolpaths) {
      // travel moves
      ctx.setLineDash([3, 4]); ctx.lineWidth = 1; ctx.strokeStyle = css("--muted"); ctx.globalAlpha = 0.5;
      ctx.beginPath();
      let px = 0, py = 0;
      for (const tp of job.toolpaths) { ctx.moveTo(X(px), Y(py)); ctx.lineTo(X(tp.p[0]), Y(tp.p[1])); px = tp.p[tp.p.length - 2]; py = tp.p[tp.p.length - 1]; }
      ctx.stroke(); ctx.setLineDash([]); ctx.globalAlpha = 1;
      // strokes
      ctx.lineWidth = 1.5; ctx.lineJoin = "round"; ctx.lineCap = "round";
      for (const tp of job.toolpaths) {
        ctx.strokeStyle = visible(tp.c);
        ctx.beginPath(); ctx.moveTo(X(tp.p[0]), Y(tp.p[1]));
        for (let i = 2; i < tp.p.length; i += 2) ctx.lineTo(X(tp.p[i]), Y(tp.p[i + 1]));
        if (tp.p.length === 2) ctx.lineTo(X(tp.p[0]) + 0.5, Y(tp.p[1]));
        ctx.stroke();
      }
    }

    // tool position
    const p = ui.status.wpos || ui.status.mpos;
    if (p) {
      const x = X(p[0]), y = Y(p[1]);
      ctx.strokeStyle = "#ef4444"; ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.moveTo(x - 12, y); ctx.lineTo(x + 12, y); ctx.moveTo(x, y - 12); ctx.lineTo(x, y + 12); ctx.stroke();
    }
  }

  function visible(color) {
    // very light strokes (white, yellow) are invisible on the light bed
    const m = /^#([0-9a-f]{6})$/i.exec(color || "");
    if (!m) return "#111827";
    const n = parseInt(m[1], 16), r = n >> 16, g = (n >> 8) & 255, b = n & 255;
    const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
    const dark = matchMedia("(prefers-color-scheme: dark)").matches;
    if (!dark && lum > 220) return "#9ca3af";
    if (dark && lum < 40) return "#e5e7eb";
    return color;
  }

  // pan + zoom
  let drag = null;
  canvas.addEventListener("pointerdown", (ev) => { drag = { x: ev.clientX, y: ev.clientY }; canvas.setPointerCapture(ev.pointerId); canvas.classList.add("dragging"); });
  canvas.addEventListener("pointermove", (ev) => {
    if (!drag || !view) return;
    view.ox += ev.clientX - drag.x; view.oy += ev.clientY - drag.y;
    drag = { x: ev.clientX, y: ev.clientY }; draw();
  });
  canvas.addEventListener("pointerup", () => { drag = null; canvas.classList.remove("dragging"); });
  canvas.addEventListener("wheel", (ev) => {
    if (!view) return;
    ev.preventDefault();
    const r = canvas.getBoundingClientRect();
    const mx = ev.clientX - r.left, my = ev.clientY - r.top;
    const k = Math.exp(-ev.deltaY * 0.0015);
    view.ox = mx - (mx - view.ox) * k; view.oy = my - (my - view.oy) * k; view.s *= k;
    draw();
  }, { passive: false });
  canvas.addEventListener("dblclick", fit);
  $("#fit-btn").addEventListener("click", fit);
  new ResizeObserver(() => (view ? draw() : fit())).observe(canvas);
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", draw);

  return { setJob, draw, fit };
})();

// ------------------------------------------------------------------ camera
const camImg = $("#camera-img"), camMsg = $("#camera-msg"), camFrame = $("#camera-frame"), cross = $("#crosshair");
$("#cam-on").checked = store.get("camOn", true);
$("#cam-cross").checked = store.get("camCross", true);

function setCamera(info) {
  ui.camera = info;
  $("#camera-meta").textContent = info.enabled ? `${info.source} · ${info.width}×${info.height} @ ${info.fps} fps` : "";
  $("#cam-snap").classList.toggle("disabled", !info.enabled);
  $("#cam-on").disabled = !info.enabled;
  updateCamera();
}

function updateCamera() {
  const info = ui.camera;
  const on = info && info.enabled && $("#cam-on").checked && !document.hidden;
  if (on) {
    if (!camImg.src.includes("/camera/stream.mjpg")) camImg.src = `/camera/stream.mjpg?t=${Date.now()}`;
    camMsg.textContent = "Connecting…";
  } else {
    camImg.removeAttribute("src");  // closes the stream so the Pi can stop the camera
    camImg.hidden = true;
    camMsg.hidden = false;
    camMsg.textContent = !info ? "" : !info.enabled ? "No camera configured on the Pi" : "Camera paused";
  }
  placeCrosshair();
}
camImg.addEventListener("load", () => { camImg.hidden = false; camMsg.hidden = true; placeCrosshair(); });
camImg.addEventListener("error", () => {
  if (!camImg.getAttribute("src")) return;
  camImg.hidden = true; camMsg.hidden = false; camMsg.textContent = "Camera stream unavailable — retrying…";
  camImg.removeAttribute("src");
  setTimeout(async () => { setCamera(await api("GET", "/camera/info")); }, 3000);
});

function placeCrosshair() {
  const show = $("#cam-cross").checked && !camImg.hidden && camImg.naturalWidth;
  cross.hidden = !show;
  if (!show) return;
  const f = camFrame.getBoundingClientRect(), i = camImg.getBoundingClientRect();
  Object.assign(cross.style, { left: `${i.left - f.left}px`, top: `${i.top - f.top}px`, width: `${i.width}px`, height: `${i.height}px` });
}
new ResizeObserver(placeCrosshair).observe(camFrame);
$("#cam-on").addEventListener("change", (ev) => { store.set("camOn", ev.target.checked); updateCamera(); });
$("#cam-cross").addEventListener("change", (ev) => { store.set("camCross", ev.target.checked); placeCrosshair(); });
document.addEventListener("visibilitychange", updateCamera);  // don't stream to a background tab

// ------------------------------------------------------------------ start
refreshPorts().catch(() => {});
loadProfiles().catch(() => {});
connectSocket();
