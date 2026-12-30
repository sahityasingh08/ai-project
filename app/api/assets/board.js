// The board of lights: every block is one piece of text in the index, and each file is a group of
// blocks. It sweeps while a question is searched, and then lights the pieces the answer came from.
// Blocks near the pointer glow, and a click or an answer sends a wave over the board.

const GAP = 0.16; // of a block
const UNLIT = [12, 20, 11], FILE = [27, 104, 15], DIM = [18, 52, 13], LIT = [57, 255, 20];
const still = matchMedia("(prefers-reduced-motion: reduce)");
const mix = (a, b, t) => `rgb(${a.map((v, i) => Math.round(v + (b[i] - v) * t)).join(" ")})`;

export class Board {
  constructor(canvas, tip, onPick) {
    Object.assign(this, { canvas, tip, onPick, files: [], places: [], grown: new Map(), lit: new Map(), heat: new Map(), waves: [] });
    this.ctx = canvas.getContext("2d");
    this.hovered = this.selected = null;
    this.scanFrom = 0;
    new ResizeObserver(() => { this.arrange(); this.draw(); }).observe(canvas);
    canvas.onmousemove = (event) => this.hover(event);
    canvas.onmouseleave = () => this.hover(null);
    canvas.onclick = (event) => {
      this.wave(event.offsetX / this.size, event.offsetY / this.size);
      if (this.hovered) onPick(this.hovered);
    };
  }

  setFiles(files) { this.files = files; this.arrange(); this.wake(); }
  wave(x, y, delay = 0) { if (!still.matches) this.waves.push({ x, y, start: performance.now() + delay }); this.wake(); }

  // Where a piece is, as a column and a row from the top
  cell(id, chunk) {
    const place = this.places.find((p) => p.f.doc_id === id);
    return place && { x: place.col + Math.floor(chunk / this.rows) + 0.42, y: this.rows - 1 - (chunk % this.rows) + 0.42 };
  }

  // The same in page coordinates
  spot(id, chunk) {
    const [cell, box] = [this.cell(id, chunk), this.canvas.getBoundingClientRect()];
    return cell && { x: box.left + cell.x * this.size, y: box.top + cell.y * this.size };
  }

  select(id) { this.selected = id; this.wake(); }
  scan(on) { this.scanFrom = on ? performance.now() : 0; if (on) this.lit = new Map(); this.wake(); }

  // What an answer used: file ID -> the numbers of its pieces
  light(citations) {
    this.lit = new Map();
    for (const c of citations) this.lit.set(c.doc_id, (this.lit.get(c.doc_id) || new Set()).add(c.chunk));
    for (const c of citations) {
      const cell = this.cell(c.doc_id, c.chunk);
      if (cell) this.wave(cell.x, cell.y);
    }
    this.wake();
  }

  // The biggest blocks with which every file still fits. A tall file takes several columns.
  arrange() {
    const { clientWidth: w, clientHeight: h } = this.canvas;
    const sharp = devicePixelRatio || 1;
    Object.assign(this.canvas, { width: w * sharp, height: h * sharp });
    this.ctx.setTransform(sharp, 0, 0, sharp, 0, 0);
    this.labels = h > 150;
    const high = h - (this.labels ? 26 : 0);
    const folders = new Map();
    for (const f of this.files) folders.set(f.folder, [...(folders.get(f.folder) || []), f]);
    for (let size = Math.min(58, high / 3); ; size *= 0.94) {
      this.size = size;
      this.rows = Math.max(1, Math.floor(high / size));
      this.cols = Math.max(1, Math.floor(w / size));
      const wide = (f) => Math.ceil(Math.max(1, f.chunks) / this.rows);
      const needed = this.files.reduce((n, f) => n + wide(f), 0) + folders.size - 1;
      if (needed > this.cols && size > 2) continue;
      let col = 0;
      this.places = [];
      this.groups = [];
      for (const [name, group] of folders) {
        const from = col;
        for (const f of group) { this.places.push({ f, col, wide: wide(f) }); col += wide(f); }
        this.groups.push({ name, from, to: col });
        col += 1; // an empty column between folders
      }
      return;
    }
  }

  hover(event) {
    if (event && !still.matches) {
      const [x, y] = [event.offsetX / this.size, event.offsetY / this.size];
      for (let c = Math.floor(x) - 3; c <= x + 3; c++) {
        for (let r = Math.floor(y) - 3; r <= y + 3; r++) {
          if (c < 0 || r < 0 || c >= this.cols || r >= this.rows) continue;
          const warm = Math.max(0, 1 - Math.hypot(c + 0.42 - x, r + 0.42 - y) / 3);
          const key = r * 10000 + c;
          if (warm > (this.heat.get(key) || 0)) this.heat.set(key, warm);
        }
      }
      this.wake();
    }
    const col = event ? Math.floor(event.offsetX / this.size) : -1;
    const place = this.places.find((p) => col >= p.col && col < p.col + p.wide);
    this.canvas.style.cursor = place ? "pointer" : "";
    this.tip.hidden = !place;
    if (place) {
      this.tip.textContent = `${place.f.file_name}, ${place.f.chunks} ${place.f.chunks === 1 ? "piece" : "pieces"} of text`;
      const x = this.canvas.offsetLeft + Math.min(event.offsetX + 14, this.canvas.clientWidth - this.tip.offsetWidth);
      Object.assign(this.tip.style, { left: `${x}px`, top: `${this.canvas.offsetTop + event.offsetY + 18}px` });
    }
    if (this.hovered !== (place?.f || null)) { this.hovered = place?.f || null; this.wake(); }
  }

  wake() {
    if (!this.waiting) this.waiting = requestAnimationFrame(() => { this.waiting = 0; if (this.draw()) this.wake(); });
  }

  // Gives true while something is still moving
  draw() {
    const { ctx, size, rows, cols } = this;
    const { clientWidth: w, clientHeight: h } = this.canvas;
    const inner = size * (1 - GAP);
    let moving = Boolean(this.scanFrom) && !still.matches;
    const sweep = this.scanFrom ? (((performance.now() - this.scanFrom) / 1300) % 1.25) * cols : -99;
    ctx.clearRect(0, 0, w, h);
    const now = performance.now();
    this.waves = this.waves.filter((v) => now - v.start < 1100);
    for (const [key, warm] of this.heat) if (warm < 0.03) this.heat.delete(key); else this.heat.set(key, warm * 0.93);
    moving ||= this.waves.length > 0 || this.heat.size > 0;
    // Extra light on a block, from the pointer and from waves
    const extra = (c, row) => {
      const r = rows - 1 - row;
      let light = (this.heat.get(r * 10000 + c) || 0) * 0.6;
      for (const v of this.waves) {
        const age = (now - v.start) / 1100;
        if (age < 0) continue;
        const off = Math.abs(Math.hypot(c + 0.42 - v.x, r + 0.42 - v.y) - age * 16);
        light = Math.max(light, (1 - off / 1.6) * (1 - age) * 0.9);
      }
      return Math.min(1, light);
    };
    const block = (col, row, colour) => {
      ctx.fillStyle = colour;
      ctx.fillRect(col * size, (rows - 1 - row) * size, inner, inner);
    };
    for (let c = 0; c < cols; c++) for (let r = 0; r < rows; r++) block(c, r, mix(UNLIT, LIT, extra(c, r) * 0.55));

    const focus = this.lit.size > 0;
    for (const { f, col } of this.places) {
      const goal = Math.max(1, f.chunks);
      const before = still.matches ? goal : this.grown.get(f.doc_id) || 0;
      const height = Math.min(goal, before + Math.max(0.35, goal / 28));
      this.grown.set(f.doc_id, height);
      moving ||= height < goal;
      const chosen = f === this.hovered || f.doc_id === this.selected;
      const used = this.lit.get(f.doc_id);
      for (let i = 0; i < Math.floor(height); i++) {
        const c = col + Math.floor(i / rows);
        const near = still.matches ? (this.scanFrom ? 0.4 : 0) : Math.max(0, 1 - Math.abs(c - sweep) / 3.5);
        const bright = (height < goal && i === Math.floor(height) - 1) || used?.has(i) || (!focus && chosen);
        ctx.shadowBlur = bright ? size * 0.55 : 0;
        ctx.shadowColor = "rgb(57 255 20 / .75)";
        const base = focus || (this.selected && !chosen) ? (used || chosen ? FILE : DIM) : FILE;
        block(c, i % rows, bright ? "rgb(57 255 20)" : mix(base, LIT, Math.max(near, extra(c, i % rows))));
      }
      ctx.shadowBlur = 0;
    }
    if (this.labels) {
      ctx.fillStyle = "#a5b2a9";
      ctx.font = `14px ${getComputedStyle(this.canvas).fontFamily}`;
      for (const { name, from, to } of this.groups) {
        const room = (to - from + 0.8) * size;
        const full = (name.split("/").pop() || "Main folder").replaceAll("_", " ");
        let text = full;
        while (text.length > 2 && ctx.measureText(text).width > room) text = `${text.replace(/…$/, "").slice(0, -1)}…`;
        if (text === full || text.length > 4) ctx.fillText(text, from * size, rows * size + 17);
      }
    }
    return moving;
  }
}
