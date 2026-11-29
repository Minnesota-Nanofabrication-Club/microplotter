/**
 * Toolpath preview: the bed, a millimetre grid, the work-origin axes, the
 * strokes in plot order, travel moves, and the current head position.
 *
 * Coordinates are machine millimetres with Y up. Scroll to zoom about the
 * pointer, drag to pan, double-click to fit the bed.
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
  text: "#7a7f87",
};

/** Colours for groups whose SVG colour is missing, repeated, or too light to see on the bed. */
const FALLBACK = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7"];

const GRID_STEPS = [0.1, 0.5, 1, 2, 5, 10, 20, 50, 100];

export class Preview {
  /** @param {HTMLCanvasElement} canvas */
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.bed = [100, 100];
    this.toolpaths = [];
    this.hasDesign = false;
    this.head = null;
    this.view = null;
    this.gridStep = 10;
    this.groupColors = new Map();
    this._bindInput();
    new ResizeObserver(() => this.fit()).observe(canvas);
  }

  /**
   * Show a design returned by GET /api/design.
   * @param {object} design
   * @param {boolean} refit  zoom to the bed afterwards
   */
  setDesign(design, refit = false) {
    const bed = [design.settings.bed_width, design.settings.bed_height];
    const bedChanged = bed[0] !== this.bed[0] || bed[1] !== this.bed[1];
    this.bed = bed;
    this.hasDesign = Boolean(design.name);
    this.toolpaths = design.job ? design.job.toolpaths : [];
    this.groupColors = this._groupColors(this.toolpaths);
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

  /** Colour used for a group in the preview (also shown next to it in the group list). */
  colorOf(group) {
    return this.groupColors.get(group);
  }

  /** Zoom so the bed and the design fill the view. */
  fit() {
    const { width, height } = this.canvas.getBoundingClientRect();
    if (!width || !height) return;
    let [x0, y0, x1, y1] = [0, 0, this.bed[0], this.bed[1]];
    for (const tp of this.toolpaths) {
      for (let i = 0; i < tp.points.length; i += 2) {
        x0 = Math.min(x0, tp.points[i]); x1 = Math.max(x1, tp.points[i]);
        y0 = Math.min(y0, tp.points[i + 1]); y1 = Math.max(y1, tp.points[i + 1]);
      }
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

    if (this.toolpaths.length) {
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = COLORS.travel;
      ctx.lineWidth = 1;
      ctx.beginPath();
      let [px, py] = [0, 0];
      for (const tp of this.toolpaths) {
        ctx.moveTo(X(px), Y(py));
        ctx.lineTo(X(tp.points[0]), Y(tp.points[1]));
        [px, py] = [tp.points.at(-2), tp.points.at(-1)];
      }
      ctx.stroke();
      ctx.setLineDash([]);

      ctx.lineWidth = 2;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      for (const tp of this.toolpaths) {
        ctx.strokeStyle = this.groupColors.get(tp.group);
        ctx.beginPath();
        ctx.moveTo(X(tp.points[0]), Y(tp.points[1]));
        for (let i = 2; i < tp.points.length; i += 2) ctx.lineTo(X(tp.points[i]), Y(tp.points[i + 1]));
        if (tp.points.length === 2) ctx.lineTo(X(tp.points[0]) + 0.01, Y(tp.points[1]));
        ctx.stroke();
      }
    }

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
    ctx.fillText(`grid ${this.gridStep} mm  ·  bed ${w} × ${h} mm`, rect.width - 10, rect.height - 8);
    if (!this.hasDesign) {
      ctx.font = "15px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("Open an SVG design to preview the toolpath", rect.width / 2, rect.height / 2 - 10);
      ctx.fillText("(File › Open SVG…, Ctrl+O)", rect.width / 2, rect.height / 2 + 12);
    }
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

  _groupColors(toolpaths) {
    const colors = new Map();
    const seen = new Set();
    for (const tp of toolpaths) {
      if (colors.has(tp.group)) continue;
      const usable = /^#[0-9a-f]{6}$/i.test(tp.color) && !seen.has(tp.color) && lightness(tp.color) < 0.85;
      colors.set(tp.group, usable ? tp.color : FALLBACK[colors.size % FALLBACK.length]);
      seen.add(tp.color);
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
