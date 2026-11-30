/**
 * Files tab: researcher folders on the microplotter. Files can be uploaded
 * from this computer, downloaded, deleted, opened as the SVG design or the
 * G-code program, and the current program or SVG can be stored.
 */

import { attempt, confirmDialog, promptDialog, recall, remember, request, showStatus } from "./ui.js";

export class FilesPanel {
  /**
   * @param {() => object|null} currentDesign  the design shown in the previews
   * @param {(design: object) => void} onOpen  called with the design after opening a stored file
   */
  constructor(currentDesign, onOpen) {
    this.currentDesign = currentDesign;
    this.onOpen = onOpen;
    this.$ = (id) => document.getElementById(id);
    this.user = recall("filesUser", null);
    this._bind();
    this.refreshUsers();
  }

  /** Reload the researcher list and the selected folder's files. */
  async refreshUsers() {
    const users = (await attempt("GET", "/api/users")) ?? [];
    const select = this.$("files-user");
    select.replaceChildren(...users.map((name) => new Option(name, name)));
    if (!users.length) {
      select.append(new Option("No researcher folders yet", ""));
      this.user = null;
    } else if (!users.includes(this.user)) {
      this.user = users[0];
    }
    select.value = this.user ?? "";
    this._updateEnabled();
    await this.refreshFiles();
  }

  /** Reload the selected folder's file list. */
  async refreshFiles() {
    const list = this.$("files-list");
    if (!this.user) {
      list.innerHTML = '<tr><td colspan="4" class="text-body-secondary">Create a researcher folder to store files</td></tr>';
      return;
    }
    const files = (await attempt("GET", `/api/files/${encodeURIComponent(this.user)}`)) ?? [];
    if (!files.length) {
      list.innerHTML = '<tr><td colspan="4" class="text-body-secondary">No files yet</td></tr>';
      return;
    }
    list.replaceChildren(...files.map((file) => this._row(file)));
  }

  /** Store the current program (or SVG) in the selected folder under a name asked for. */
  async saveCurrent(what = "program") {
    const design = this.currentDesign();
    if (!this.user) {
      showStatus("Create or choose a researcher folder on the Files tab first");
      return;
    }
    const fallback = what === "svg" ? design?.svg?.name ?? "design.svg" : design?.name ?? "program.gcode";
    const name = await promptDialog(what === "svg" ? "Save SVG" : "Save G-code", `File name in ${this.user}'s folder`, fallback);
    if (!name) return;
    const path = `/api/files/${encodeURIComponent(this.user)}/save`;
    try {
      await request("POST", path, { what, name });
    } catch (err) {
      if (!/already exists/.test(err.message)) {
        showStatus(`Error: ${err.message}`, "error");
        return;
      }
      if (!(await confirmDialog("Replace file", `${name} already exists in ${this.user}'s folder. Replace it?`))) return;
      if (!(await attempt("POST", path, { what, name, overwrite: true }))) return;
    }
    await this.refreshFiles();
  }

  _row(file) {
    const row = document.createElement("tr");
    const name = Object.assign(document.createElement("td"), { className: "file-name", textContent: file.name, title: file.name });
    const size = Object.assign(document.createElement("td"), { className: "text-end", textContent: formatSize(file.size) });
    const modified = Object.assign(document.createElement("td"), { textContent: file.modified.replace("T", " ").slice(0, 16) });
    const actions = Object.assign(document.createElement("td"), { className: "file-actions" });
    const base = `/api/files/${encodeURIComponent(this.user)}/${encodeURIComponent(file.name)}`;
    if (file.kind !== "other") {
      actions.append(this._button("box-arrow-in-right", `Open ${file.kind === "svg" ? "as the SVG design" : "as the G-code program"}`, async () => {
        const design = await attempt("POST", `${base}/open`);
        if (design) this.onOpen(design);
      }));
    }
    actions.append(this._button("download", "Download to this computer", () => { window.location.href = base; }));
    actions.append(this._button("trash", "Delete from the microplotter", async () => {
      if (!(await confirmDialog("Delete file", `Delete ${file.name} from ${this.user}'s folder?`))) return;
      if (await attempt("DELETE", base)) {
        showStatus(`Deleted ${file.name}`);
        await this.refreshFiles();
      }
    }));
    row.append(name, size, modified, actions);
    return row;
  }

  _button(icon, title, onClick) {
    const button = Object.assign(document.createElement("button"), { className: "btn btn-sm btn-link", title });
    button.innerHTML = `<i class="bi bi-${icon}"></i>`;
    button.addEventListener("click", onClick);
    return button;
  }

  _bind() {
    this.$("files-user").addEventListener("change", (event) => {
      this.user = event.target.value || null;
      remember("filesUser", this.user);
      this.refreshFiles();
    });
    this.$("files-add-user").addEventListener("click", async () => {
      const name = await promptDialog("New researcher", "Folder name (letters, digits, . _ -)");
      if (!name) return;
      if (await attempt("POST", "/api/users", { name })) {
        this.user = name;
        remember("filesUser", name);
        showStatus(`Created the folder for ${name}`);
        await this.refreshUsers();
      }
    });
    this.$("files-refresh").addEventListener("click", () => this.refreshFiles());
    this.$("files-save-svg").addEventListener("click", () => this.saveCurrent("svg"));
    this.$("files-upload").addEventListener("click", () => this.$("files-upload-input").click());
    this.$("files-upload-input").addEventListener("change", async (event) => {
      for (const file of event.target.files) await this._upload(file);
      event.target.value = "";
      await this.refreshFiles();
    });
    document.getElementById("files-tab").addEventListener("shown.bs.tab", () => this.refreshUsers());
  }

  async _upload(file) {
    const path = `/api/files/${encodeURIComponent(this.user)}/${encodeURIComponent(file.name)}`;
    const data = await file.arrayBuffer();
    let response = await fetch(path, { method: "PUT", body: data });
    if (response.status === 409) {
      const message = (await response.json()).error;
      if (!/already exists/.test(message)) {
        showStatus(`Error: ${message}`, "error");
        return;
      }
      if (!(await confirmDialog("Replace file", `${file.name} already exists in ${this.user}'s folder. Replace it?`))) return;
      response = await fetch(`${path}?overwrite=1`, { method: "PUT", body: data });
    }
    if (response.ok) showStatus(`Uploaded ${file.name} to ${this.user}'s folder`);
    else showStatus(`Error: ${(await response.json()).error}`, "error");
  }

  _updateEnabled() {
    for (const element of document.querySelectorAll("#tab-files [data-files]")) element.disabled = !this.user;
  }
}

/** Human-readable file size. */
function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} kB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
