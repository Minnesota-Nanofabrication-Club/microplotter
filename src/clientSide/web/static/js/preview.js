/**
 * Toolpath preview drawn from the G-code program: the bed, a millimetre
 * grid, the work-origin axes, draw moves in their group's colour, travel
 * moves dashed, and the current head position.
 *
 * While a job runs, moves already sent are drawn solid and the rest faded.
 * The moves of the line under the editor's cursor are highlighted.
 *
 * Coordinates are machine millimetres with Y up. Scroll to zoom about the
 * pointer, drag to pan, double-click to fit.
 */

const COLORS = {
  background: "#f6f7f9",
  bedFill: "#ffffff",
  bedEdge: "#b9bec6",
  gridMinor: "rgba(0, 0, 0, 0.05)",
  gridMajor: "rgba(0, 0, 0, 0.13)",
  travel: "#9aa1ab",
  xAxis: "#d93025",
  yAxis: "#1e8e3e",
  marker: "#d93025",
  highlight: "#ff8c00",
  text: "#7a7f87",
};

/** Colours for groups whose SVG colour is missing, repeated, or too light to see on the bed. */
const FALLBACK = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7"];
const GRID_STEPS = [0.1, 0.5, 1, 2, 5, 10, 20, 50, 100];
const PENDING_ALPHA = 0.3;

export class Preview {
  /** @param {HTMLCanvasElement} canvas */
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.bed = [100, 100];
    this.paths = [];
    this.hasProgram = false;
    this.head = null;
    this.view = null;
    this.gridStep = 10;
    this.groupColors = new Map();
    this.progress = null;
    this.highlightLine = null;
    this.emptyMessage = ["Open a G-code file or an SVG design to preview the toolpath", "(Open G-code, Open SVG)"];
    this._bindInput();
    new ResizeObserver(() => this.fit()).observe(canvas);
  }

  /**
   * Show a design returned by the API.
   * @param {object} design
   * @param {boolean} refit  zoom to fit afterwards
   */
  setDesign(design, refit = false) {
    const bed = [design.settings.bed_width, design.settings.bed_height];
    const bedChanged = bed[0] !== this.bed[0] || bed[1] !== this.bed[1];
    this.bed = bed;
    this.paths = design.program.paths;
    this.hasProgram = design.program.step_count > 0;
    this.groupColors = this._groupColors(design.program.groups, design.svg?.colors ?? {});
    if (refit || bedChanged || !this.view) this.fit();
    else this.draw();
  }

  /** Show the head at work position [x, y], or hide the marker with null. */
  setHead(position) {
    const same = position && this.head && position[0] === this.head[0] && position[1] === this.head[1];
    if (same || (!position && !this.head)) return;
    this.head = position;
    this.draw();
  }

  /** Number of program lines sent to the machine, or null when no job runs. */
  setProgress(steps) {
    if (steps === this.progress) return;
    this.progress = steps;
    this.draw();
  }

  /** Highlight the moves made by a 1-based program line (null for none). */
  setHighlight(line) {
    if (line === this.highlightLine) return;
    this.highlightLine = line;
    this.draw();
  }

  /** Colour used for a group (also shown next to it in the Export tab's group list). */
  colorOf(group) {
    return this.groupColors.get(group);
  }

  /** Zoom so the bed and the content fill the view. */
  fit() {
    const { width, height } = this.canvas.getBoundingClientRect();
    if (!width || !height) return;
    let [x0, y0, x1, y1] = [0, 0, this.bed[0], this.bed[1]];
    const content = this._contentBounds();
    if (content) {
      x0 = Math.min(x0, content[0]); y0 = Math.min(y0, content[1]);
      x1 = Math.max(x1, content[2]); y1 = Math.max(y1, content[3]);
    }
    const pad = Math.max(x1 - x0, y1 - y0) * 0.05;
    [x0, y0, x1, y1] = [x0 - pad, y0 - pad, x1 + pad, y1 + pad];
    const scale = Math.min(width / (x1 - x0), height / (y1 - y0));
    this.view = {
      scale,
      ox: (width - (x1 - x0) * scale) / 2 - x0 * scale,
      oy: (height + (y1 - y0) * scale) / 2 + y0 * scale,
    };
    this.draw();
  }

  /** Repaint everything. */
  draw() {
    if (!this.view) return;
    const ctx = this.ctx;
    const rect = this.canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.round(rect.width * dpr);
    this.canvas.height = Math.round(rect.height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = COLORS.background;
    ctx.fillRect(0, 0, rect.width, rect.height);

    const { scale, ox, oy } = this.view;
    const X = (x) => ox + x * scale;
    const Y = (y) => oy - y * scale;
    const [w, h] = this.bed;

    ctx.fillStyle = COLORS.bedFill;
    ctx.fillRect(X(0), Y(h), w * scale, h * scale);
    this._drawGrid(X, Y);
    ctx.strokeStyle = COLORS.bedEdge;
    ctx.lineWidth = 1;
    ctx.strokeRect(X(0) + 0.5, Y(h) + 0.5, w * scale, h * scale);

    const axis = Math.max(w, h) / 12;
    this._line(X(0), Y(0), X(axis), Y(0), COLORS.xAxis, 2);
    this._line(X(0), Y(0), X(0), Y(axis), COLORS.yAxis, 2);

    this._drawContent(X, Y);

    if (this.head) {
      const r = (Math.max(w, h) / 100) * scale;
      ctx.beginPath();
      ctx.arc(X(this.head[0]), Y(this.head[1]), Math.max(r, 3), 0, 2 * Math.PI);
      ctx.fillStyle = "rgba(217, 48, 37, 0.27)";
      ctx.fill();
      ctx.strokeStyle = COLORS.marker;
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    ctx.fillStyle = COLORS.text;
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "bottom";
    ctx.fillText(`grid ${this.gridStep} mm  ·  stage ${w} × ${h} mm`, rect.width - 10, rect.height - 8);
    if (!this.hasProgram) {
      ctx.font = "15px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(this.emptyMessage[0], rect.width / 2, rect.height / 2 - 10);
      ctx.fillText(this.emptyMessage[1], rect.width / 2, rect.height / 2 + 12);
    }
  }

  /** Draw the program's moves and the highlighted line (overridden by SvgPreview). */
  _drawContent(X, Y) {
    const ctx = this.ctx;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    for (const path of this.paths) {
      const travel = path.kind === "travel";
      ctx.setLineDash(travel ? [4, 4] : []);
      ctx.lineWidth = travel ? 1 : 2;
      const color = travel ? COLORS.travel : this.groupColors.get(path.group) ?? FALLBACK[0];
      this._strokePath(path, X, Y, color);
    }
    ctx.setLineDash([]);

    if (this.highlightLine !== null) {
      ctx.lineWidth = 5;
      ctx.strokeStyle = COLORS.highlight;
      ctx.beginPath();
      for (const path of this.paths) {
        for (let i = 1; i < path.lines.length; i++) {
          if (path.lines[i] !== this.highlightLine) continue;
          ctx.moveTo(X(path.points[2 * i - 2]), Y(path.points[2 * i - 1]));
          ctx.lineTo(X(path.points[2 * i]), Y(path.points[2 * i + 1]));
        }
      }
      ctx.stroke();
    }
  }

  /** Extent of the content in stage mm, or null (overridden by SvgPreview). */
  _contentBounds() {
    let bounds = null;
    for (const path of this.paths) {
      for (let i = 0; i < path.points.length; i += 2) {
        const [x, y] = [path.points[i], path.points[i + 1]];
        bounds = bounds ? [Math.min(bounds[0], x), Math.min(bounds[1], y), Math.max(bounds[2], x), Math.max(bounds[3], y)] : [x, y, x, y];
      }
    }
    return bounds;
  }

  /**
   * Stroke one path. During a job, runs of segments already sent are drawn
   * solid and the others faded; each run is stroked as one polyline.
   */
  _strokePath(path, X, Y, color) {
    const ctx = this.ctx;
    const points = path.points;
    const count = points.length / 2;
    if (count < 2) return;
    let runStart = 0;
    const doneAt = (i) => this.progress === null || path.steps[i] <= this.progress;
    let runDone = doneAt(1);
    const flush = (end) => {
      ctx.globalAlpha = runDone ? 1 : PENDING_ALPHA;
      ctx.strokeStyle = color;
      ctx.beginPath();
      ctx.moveTo(X(points[2 * runStart]), Y(points[2 * runStart + 1]));
      for (let i = runStart + 1; i <= end; i++) ctx.lineTo(X(points[2 * i]), Y(points[2 * i + 1]));
      ctx.stroke();
    };
    for (let i = 2; i < count; i++) {
      const done = doneAt(i);
      if (done !== runDone) {
        flush(i - 1);
        runStart = i - 1;
        runDone = done;
      }
    }
    flush(count - 1);
    ctx.globalAlpha = 1;
  }

  /** Grid inside the bed: about 10–25 cells across, every fifth line darker. */
  _drawGrid(X, Y) {
    const [w, h] = this.bed;
    const span = Math.max(w, h);
    const minor = GRID_STEPS.find((s) => span / s <= 25) ?? 100;
    this.gridStep = minor;
    for (const [limit, horizontal] of [[w, false], [h, true]]) {
      for (let i = 1; i * minor < limit - 1e-9; i++) {
        const v = i * minor;
        const color = i % 5 === 0 ? COLORS.gridMajor : COLORS.gridMinor;
        if (horizontal) this._line(X(0), Y(v), X(w), Y(v), color, 1);
        else this._line(X(v), Y(0), X(v), Y(h), color, 1);
      }
    }
  }

  _line(x0, y0, x1, y1, color, width) {
    const ctx = this.ctx;
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.beginPath();
    ctx.moveTo(Math.round(x0) + 0.5, Math.round(y0) + 0.5);
    ctx.lineTo(Math.round(x1) + 0.5, Math.round(y1) + 0.5);
    ctx.stroke();
  }

  /** Map each group to its SVG colour when usable, else to a fallback colour. */
  _groupColors(groups, svgColors) {
    const colors = new Map();
    const seen = new Set();
    for (const group of groups) {
      const color = svgColors[group];
      const usable = /^#[0-9a-f]{6}$/i.test(color ?? "") && !seen.has(color) && lightness(color) < 0.85;
      colors.set(group, usable ? color : FALLBACK[colors.size % FALLBACK.length]);
      if (color) seen.add(color);
    }
    return colors;
  }

  _bindInput() {
    const canvas = this.canvas;
    let drag = null;
    canvas.addEventListener("pointerdown", (event) => {
      drag = { x: event.clientX, y: event.clientY };
      canvas.setPointerCapture(event.pointerId);
      canvas.classList.add("panning");
    });
    canvas.addEventListener("pointermove", (event) => {
      if (!drag || !this.view) return;
      this.view.ox += event.clientX - drag.x;
      this.view.oy += event.clientY - drag.y;
      drag = { x: event.clientX, y: event.clientY };
      this.draw();
    });
    canvas.addEventListener("pointerup", () => {
      drag = null;
      canvas.classList.remove("panning");
    });
    canvas.addEventListener("wheel", (event) => {
      if (!this.view) return;
      event.preventDefault();
      const rect = canvas.getBoundingClientRect();
      const mx = event.clientX - rect.left;
      const my = event.clientY - rect.top;
      const factor = event.deltaY < 0 ? 1.25 : 0.8;
      this.view.ox = mx - (mx - this.view.ox) * factor;
      this.view.oy = my - (my - this.view.oy) * factor;
      this.view.scale *= factor;
      this.draw();
    }, { passive: false });
    canvas.addEventListener("dblclick", () => this.fit());
  }
}

/** HSL lightness (0–1) of a #rrggbb colour. */
function lightness(hex) {
  const n = parseInt(hex.slice(1), 16);
  const r = (n >> 16) / 255;
  const g = ((n >> 8) & 255) / 255;
  const b = (n & 255) / 255;
  return (Math.max(r, g, b) + Math.min(r, g, b)) / 2;
}

/**
 * The SVG drawn on the stage where the conversion places it. The browser
 * renders the SVG itself (fills and all), so this shows the source drawing,
 * while the G-code preview shows what the machine will do.
 */
export class SvgPreview extends Preview {
  constructor(canvas) {
    super(canvas);
    this.image = null;
    this.placement = null;
    this.emptyMessage = ["Open an SVG design to see it on the stage", "(Open SVG)"];
  }

  /**
   * Show the design's SVG with its placement ({a, d, e, f, page}), or nothing.
   * @param {object} design
   * @param {boolean} refit
   */
  setSvg(design, refit = false) {
    this.bed = [design.settings.bed_width, design.settings.bed_height];
    const svg = design.svg;
    this.placement = svg?.placement ?? null;
    this.hasProgram = Boolean(svg);
    if (!svg) {
      this.image = null;
      this.draw();
      return;
    }
    const image = new Image();
    image.onload = () => {
      this.image = image;
      if (refit || !this.view) this.fit();
      else this.draw();
    };
    image.src = `/api/svg?r=${design.revision}`;
  }

  _drawContent(X, Y) {
    if (!this.image || !this.placement?.page) return;
    const { a, d, e, f, page } = this.placement;
    const { scale, ox, oy } = this.view;
    const ctx = this.ctx;
    ctx.save();
    ctx.transform(scale * a, 0, 0, -scale * d, ox + scale * e, oy - scale * f);
    ctx.globalAlpha = 0.9;
    ctx.drawImage(this.image, 0, 0, page[0], page[1]);
    ctx.globalAlpha = 1;
    ctx.lineWidth = 1 / (scale * Math.abs(a));
    ctx.setLineDash([4 / (scale * Math.abs(a)), 4 / (scale * Math.abs(a))]);
    ctx.strokeStyle = "#2f6fdb";
    ctx.strokeRect(0, 0, page[0], page[1]);
    ctx.restore();
  }

  _contentBounds() {
    if (!this.placement?.page) return null;
    const { a, d, e, f, page } = this.placement;
    const xs = [e, a * page[0] + e];
    const ys = [f, d * page[1] + f];
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  }
}
