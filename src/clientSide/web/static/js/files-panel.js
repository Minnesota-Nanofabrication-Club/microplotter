/**
 * Researcher files on the microplotter.
 *
 * FileBrowser shows one researcher folder at a time and the project
 * sub-folders inside it, with a breadcrumb to go back up. It is used twice:
 *
 * - FilesPanel (the Files tab) manages files: upload, download, delete,
 *   create researchers and project folders, store the current program or SVG.
 * - OpenDialog (File › Load file…, the Job box's Load file… and the
 *   preview's Change file…) only opens files, from a folder or from this
 *   computer.
 *
 * Both remember the researcher and folder last shown, so the dialog opens
 * where the Files tab was.
 */

import { attempt, confirmDialog, promptDialog, recall, remember, request, showStatus } from "./ui.js";

const KIND_ICONS = { folder: "folder-fill", svg: "file-earmark-image", gcode: "file-earmark-code", other: "file-earmark" };

/** URL path of a researcher's file or folder, each part encoded. */
function filePath(user, path) {
  return `/api/files/${encodeURIComponent(user)}/${path.split("/").map(encodeURIComponent).join("/")}`;
}

/** "a/b" + "c" → "a/b/c". */
function joinPath(folder, name) {
  return folder ? `${folder}/${name}` : name;
}

/** One researcher folder and its project sub-folders, with a breadcrumb; see the module comment. */
export class FileBrowser {
  /**
   * @param {HTMLElement} root  element holding the [data-role] controls
   * @param {object} options
   * @param {boolean} options.manage  show download and delete buttons
   * @param {(design: object) => void} options.onOpen  called with the design after opening a file
   * @param {() => void} [options.onChange]  called after the researcher or folder changes
   */
  constructor(root, { manage, onOpen, onChange = () => {} }) {
    this.root = root;
    this.manage = manage;
    this.onOpen = onOpen;
    this.onChange = onChange;
    this.user = recall("filesUser", null);
    this.folder = recall("filesFolder", "");
    this.role = (name) => root.querySelector(`[data-role="${name}"]`);
    this._bind();
  }

  /** "alice" or "alice / wafer-12" for messages. */
  get location() {
    return this.folder ? `${this.user} / ${this.folder.replaceAll("/", " / ")}` : this.user;
  }

  /** Reload the researcher list and the current folder. */
  async refreshUsers() {
    this.user = recall("filesUser", this.user);
    this.folder = recall("filesFolder", this.folder);
    const users = (await attempt("GET", "/api/users")) ?? [];
    const select = this.role("user");
    select.replaceChildren(...users.map((name) => new Option(name, name)));
    if (!users.length) {
      select.append(new Option("No researcher folders yet", ""));
      this.user = null;
    } else if (!users.includes(this.user)) {
      this.user = users[0];
      this.folder = "";
    }
    select.value = this.user ?? "";
    await this.refresh();
  }

  /** Reload the current folder's contents. */
  async refresh() {
    const list = this.role("list");
    this._showCrumbs();
    this.onChange();
    if (!this.user) {
      list.innerHTML = '<tr><td colspan="4" class="text-body-secondary">Create a researcher folder to store files</td></tr>';
      return;
    }
    let entries;
    try {
      entries = await request("GET", `/api/files/${encodeURIComponent(this.user)}?folder=${encodeURIComponent(this.folder)}`);
    } catch (err) {
      if (this.folder) {
        // The folder was deleted or renamed elsewhere: go back to the researcher folder.
        this._go("");
        return;
      }
      showStatus(`Error: ${err.message}`, "error");
      entries = [];
    }
    if (!entries.length) {
      list.innerHTML = `<tr><td colspan="4" class="text-body-secondary">${this.folder ? "This folder is empty" : "No files yet"}</td></tr>`;
      return;
    }
    list.replaceChildren(...entries.map((entry) => this._row(entry)));
  }

  /** Show a sub-folder ("" for the researcher folder). */
  _go(folder) {
    this.folder = folder;
    remember("filesFolder", folder);
    this.refresh();
  }

  _showCrumbs() {
    const crumbs = this.role("crumbs");
    crumbs.replaceChildren();
    if (!this.user) return;
    const parts = this.folder ? this.folder.split("/") : [];
    const add = (label, folder, current) => {
      const item = document.createElement(current ? "span" : "button");
      item.className = current ? "crumb crumb-current" : "crumb btn btn-link btn-sm";
      item.textContent = label;
      if (!current) {
        item.type = "button";
        item.title = `Show ${label}`;
        item.addEventListener("click", () => this._go(folder));
      }
      crumbs.append(item);
    };
    add(this.user, "", !parts.length);
    parts.forEach((part, i) => {
      crumbs.append(Object.assign(document.createElement("span"), { className: "crumb-sep", textContent: "/" }));
      add(part, parts.slice(0, i + 1).join("/"), i === parts.length - 1);
    });
    this.role("up").disabled = !parts.length;
  }

  _row(entry) {
    const row = document.createElement("tr");
    const name = Object.assign(document.createElement("td"), { className: "file-name", title: entry.name });
    name.innerHTML = `<i class="bi bi-${KIND_ICONS[entry.kind] ?? KIND_ICONS.other}"></i> `;
    name.append(entry.name);
    const size = Object.assign(document.createElement("td"), {
      className: "text-end",
      textContent: entry.kind === "folder" ? `${entry.size} item${entry.size === 1 ? "" : "s"}` : formatSize(entry.size),
    });
    const modified = Object.assign(document.createElement("td"), { textContent: entry.modified.replace("T", " ").slice(0, 16) });
    const actions = Object.assign(document.createElement("td"), { className: "file-actions" });
    const url = filePath(this.user, entry.path);

    if (entry.kind === "folder") {
      row.classList.add("file-folder");
      row.title = `Open the folder ${entry.name}`;
      row.addEventListener("click", (event) => {
        if (!event.target.closest("button")) this._go(entry.path);
      });
      if (this.manage) {
        actions.append(this._button("trash", "Delete this folder (it must be empty)", async () => {
          if (!(await confirmDialog("Delete folder", `Delete the empty folder ${entry.name}?`))) return;
          if (await attempt("DELETE", url)) await this.refresh();
        }));
      }
    } else {
      const open = async () => {
        const design = await attempt("POST", `${url}/open`);
        if (design) this.onOpen(design);
      };
      if (entry.kind !== "other") {
        actions.append(this._button("box-arrow-in-right", `Load ${entry.kind === "svg" ? "as the SVG design" : "as the G-code program"}`, open));
        if (!this.manage) {
          row.classList.add("file-openable");
          row.title = `Load ${entry.name}`;
          row.addEventListener("click", (event) => {
            if (!event.target.closest("button")) open();
          });
        }
      }
      if (this.manage) {
        actions.append(this._button("download", "Download to this computer", () => { window.location.href = url; }));
        actions.append(this._button("trash", "Delete from the microplotter", async () => {
          if (!(await confirmDialog("Delete file", `Delete ${entry.name} from ${this.location}?`))) return;
          if (await attempt("DELETE", url)) {
            showStatus(`Deleted ${entry.name}`);
            await this.refresh();
          }
        }));
      }
    }
    row.append(name, size, modified, actions);
    return row;
  }

  _button(icon, title, onClick) {
    const button = Object.assign(document.createElement("button"), { className: "btn btn-sm btn-link", title, type: "button" });
    button.innerHTML = `<i class="bi bi-${icon}"></i>`;
    button.addEventListener("click", onClick);
    return button;
  }

  _bind() {
    this.role("user").addEventListener("change", (event) => {
      this.user = event.target.value || null;
      remember("filesUser", this.user);
      this._go("");
    });
    this.role("up").addEventListener("click", () => this._go(this.folder.split("/").slice(0, -1).join("/")));
    this.role("new-folder")?.addEventListener("click", async () => {
      if (!this.user) {
        showStatus("Create or choose a researcher folder first");
        return;
      }
      const name = await promptDialog("New project folder", `Folder name in ${this.location} (letters, digits, spaces, . _ - ( ))`);
      if (!name) return;
      const path = joinPath(this.folder, name);
      if (await attempt("POST", `/api/files/${encodeURIComponent(this.user)}/folders`, { path })) {
        showStatus(`Created the folder ${name}`);
        this._go(path);
      }
    });
    this.role("add-user")?.addEventListener("click", async () => {
      const name = await promptDialog("New researcher", "Folder name (letters, digits, . _ -)");
      if (!name) return;
      if (await attempt("POST", "/api/users", { name })) {
        this.user = name;
        remember("filesUser", name);
        remember("filesFolder", "");
        this.folder = "";
        showStatus(`Created the folder for ${name}`);
        await this.refreshUsers();
      }
    });
  }
}

/** The Files tab. */
export class FilesPanel {
  /**
   * @param {() => object|null} currentDesign  the design shown in the previews
   * @param {(design: object) => void} onOpen  called with the design after opening a stored file
   */
  constructor(currentDesign, onOpen) {
    this.currentDesign = currentDesign;
    this.$ = (id) => document.getElementById(id);
    this.browser = new FileBrowser(this.$("files-browser"), { manage: true, onOpen, onChange: () => this._updateEnabled() });
    this._bind();
    this.browser.refreshUsers();
  }

  /** Store the current program (or SVG) in the folder shown, under a name asked for. */
  async saveCurrent(what = "program") {
    const { user, folder } = this.browser;
    if (!user) {
      showStatus("Create or choose a researcher folder on the Files tab first");
      return;
    }
    const design = this.currentDesign();
    const fallback = what === "svg" ? design?.svg?.name ?? "design.svg" : design?.name ?? "program.gcode";
    const name = await promptDialog(what === "svg" ? "Save SVG" : "Save G-code", `File name in ${this.browser.location}`, fallback);
    if (!name) return;
    const url = `/api/files/${encodeURIComponent(user)}/save`;
    try {
      await request("POST", url, { what, name, folder });
    } catch (err) {
      if (!/already exists/.test(err.message)) {
        showStatus(`Error: ${err.message}`, "error");
        return;
      }
      if (!(await confirmDialog("Replace file", `${name} already exists in ${this.browser.location}. Replace it?`))) return;
      if (!(await attempt("POST", url, { what, name, folder, overwrite: true }))) return;
    }
    await this.browser.refresh();
  }

  _bind() {
    this.$("files-refresh").addEventListener("click", () => this.browser.refresh());
    this.$("files-save-svg").addEventListener("click", () => this.saveCurrent("svg"));
    this.$("files-upload").addEventListener("click", () => this.$("files-upload-input").click());
    this.$("files-upload-input").addEventListener("change", async (event) => {
      for (const file of event.target.files) await this._upload(file);
      event.target.value = "";
      await this.browser.refresh();
    });
    document.getElementById("files-tab").addEventListener("shown.bs.tab", () => this.browser.refreshUsers());
  }

  async _upload(file) {
    const { user, folder } = this.browser;
    const url = filePath(user, joinPath(folder, file.name));
    const data = await file.arrayBuffer();
    let response = await fetch(url, { method: "PUT", body: data });
    if (response.status === 409) {
      const message = (await response.json()).error;
      if (!/already exists/.test(message)) {
        showStatus(`Error: ${message}`, "error");
        return;
      }
      if (!(await confirmDialog("Replace file", `${file.name} already exists in ${this.browser.location}. Replace it?`))) return;
      response = await fetch(`${url}?overwrite=1`, { method: "PUT", body: data });
    }
    if (response.ok) showStatus(`Uploaded ${file.name} to ${this.browser.location}`);
    else showStatus(`Error: ${(await response.json()).error}`, "error");
  }

  _updateEnabled() {
    for (const element of document.querySelectorAll("#tab-files [data-files]")) element.disabled = !this.browser?.user;
  }
}

/** The Load file dialog: a file from a researcher folder, or from this computer. */
export class OpenDialog {
  /** @param {(design: object) => void} onOpen  called with the design after opening a stored file */
  constructor(onOpen) {
    this.element = document.getElementById("open-dialog");
    this.browser = new FileBrowser(document.getElementById("open-browser"), {
      manage: false,
      onOpen: (design) => {
        this.hide();
        onOpen(design);
      },
    });
    // The "from this computer" buttons run the open-gcode / open-svg commands; close the dialog first.
    for (const button of this.element.querySelectorAll("[data-command]")) button.addEventListener("click", () => this.hide());
  }

  /** Show the dialog at the researcher folder last used. */
  show() {
    this.browser.refreshUsers();
    bootstrap.Modal.getOrCreateInstance(this.element).show();
  }

  /** Close the dialog. */
  hide() {
    bootstrap.Modal.getOrCreateInstance(this.element).hide();
  }
}

/** Human-readable file size. */
function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} kB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
