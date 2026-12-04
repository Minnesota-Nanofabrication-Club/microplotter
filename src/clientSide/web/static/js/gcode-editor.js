/**
 * The G-code tab: a Monaco editor with G-code syntax colouring, warnings
 * from the program parser shown on their lines, and the cursor line reported
 * so the preview can highlight it.
 *
 * Monaco is loaded on first use from static/vendor/monaco through its AMD
 * loader (vendor/monaco/vs/loader.js, included by index.html).
 */

const EDIT_DELAY_MS = 400;
/** Cursor-change sources that are not the user moving the cursor. */
const PROGRAMMATIC_CURSOR = new Set(["api", "restoreState", "modelChange"]);
let monacoReady = null;

/** Load Monaco once and register the G-code language. */
function loadMonaco() {
  if (monacoReady) return monacoReady;
  const base = window.MONACO_BASE;
  self.MonacoEnvironment = { getWorkerUrl: () => `${base}/base/worker/workerMain.js` };
  monacoReady = new Promise((resolve, reject) => {
    window.require.config({ paths: { vs: base } });
    window.require(["vs/editor/editor.main"], () => {
      registerGcode(window.monaco);
      resolve(window.monaco);
    }, reject);
  });
  return monacoReady;
}

/** Syntax colouring for G-code: comments, G and M commands, axis and parameter words, $ commands. */
function registerGcode(monaco) {
  monaco.languages.register({ id: "gcode" });
  monaco.languages.setMonarchTokensProvider("gcode", {
    ignoreCase: true,
    tokenizer: {
      root: [
        [/;.*$/, "comment"],
        [/\(.*?\)/, "comment"],
        [/^\s*\$.*$/, "keyword.control"],
        [/[G]\s*[-+]?\d+(\.\d+)?/, "keyword"],
        [/[M]\s*[-+]?\d+/, "type"],
        [/[XYZIJKR]\s*[-+]?(\d+\.?\d*|\.\d+)/, "number"],
        [/[FSPTN]\s*[-+]?(\d+\.?\d*|\.\d+)/, "variable"],
        [/\s+/, "white"],
      ],
    },
  });
  monaco.languages.setLanguageConfiguration("gcode", { comments: { lineComment: ";", blockComment: ["(", ")"] } });
  monaco.editor.defineTheme("microplotter", {
    base: "vs",
    inherit: true,
    rules: [
      { token: "comment", foreground: "6a737d", fontStyle: "italic" },
      { token: "keyword", foreground: "1f5bd1", fontStyle: "bold" },
      { token: "type", foreground: "8a2cc2", fontStyle: "bold" },
      { token: "number", foreground: "1d1d1f" },
      { token: "variable", foreground: "a35200" },
      { token: "keyword.control", foreground: "b3261e" },
    ],
    colors: {},
  });
}

/** The Monaco editor in the G-code tab, created the first time the tab is shown. */
export class GcodeEditor {
  /**
   * @param {HTMLElement} container
   * @param {(text: string) => void} onEdit  called with the full text after the user stops typing
   * @param {(line: number) => void} onCursor  called with the 1-based line under the cursor
   */
  constructor(container, onEdit, onCursor) {
    this.container = container;
    this.onEdit = onEdit;
    this.onCursor = onCursor;
    this.editor = null;
    this.text = "";
    this.warnings = [];
    this.readOnly = false;
    this.timer = null;
    this.applying = false;
  }

  /** True while typed changes have not been sent yet. */
  get pending() {
    return this.timer !== null;
  }

  /** Create the editor the first time the tab is shown. */
  async open() {
    if (this.editor) return;
    const monaco = await loadMonaco();
    this.monaco = monaco;
    this.editor = monaco.editor.create(this.container, {
      value: this.text,
      language: "gcode",
      theme: "microplotter",
      automaticLayout: true,
      fontSize: 13,
      minimap: { enabled: true },
      scrollBeyondLastLine: false,
      renderWhitespace: "none",
      wordWrap: "off",
      readOnly: this.readOnly,
    });
    this.editor.onDidChangeModelContent(() => {
      if (this.applying) return;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => {
        this.timer = null;
        this.text = this.editor.getValue();
        this.onEdit(this.text);
      }, EDIT_DELAY_MS);
    });
    // Report only cursor moves made by the user. Replacing the text (a new file, a conversion,
    // another browser's edit) also moves the cursor; reporting those highlighted whatever
    // moves happened to be on the old cursor line in the new program.
    this.editor.onDidChangeCursorPosition((event) => {
      if (this.applying || PROGRAMMATIC_CURSOR.has(event.source)) return;
      this.onCursor(event.position.lineNumber);
    });
    this._applyMarkers();
  }

  /** Replace the text, keeping the cursor and scroll position, without reporting it as an edit. */
  setText(text) {
    this.text = text;
    if (!this.editor || this.editor.getValue() === text) return;
    const view = this.editor.saveViewState();
    this.applying = true;
    this.editor.setValue(text);
    this.applying = false;
    this.editor.restoreViewState(view);
  }

  /** Show parser warnings ({line, message}) as squiggles in the margin and text. */
  setWarnings(warnings) {
    this.warnings = warnings;
    this._applyMarkers();
  }

  /** Prevent editing, e.g. while a job runs. */
  setReadOnly(readOnly) {
    this.readOnly = readOnly;
    this.editor?.updateOptions({ readOnly });
  }

  /** Scroll to a line and put the cursor on it. */
  revealLine(line) {
    if (!this.editor) return;
    this.editor.revealLineInCenter(line);
    this.editor.setPosition({ lineNumber: line, column: 1 });
    this.onCursor(line);
  }

  _applyMarkers() {
    if (!this.editor) return;
    const model = this.editor.getModel();
    const markers = this.warnings.map((w) => ({
      startLineNumber: w.line,
      endLineNumber: w.line,
      startColumn: 1,
      endColumn: model.getLineMaxColumn(Math.min(w.line, model.getLineCount())),
      message: w.message,
      severity: this.monaco.MarkerSeverity.Warning,
    }));
    this.monaco.editor.setModelMarkers(model, "microplotter", markers);
  }
}
