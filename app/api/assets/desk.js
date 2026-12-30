// The table: every file lies on it as the thing it is, such as a sheet, a photo or a strip of film.
// Files can be moved around. A click asks only that file. While there is a conversation they lie in a row.

const [W, H] = [150, 186]; // the size of one file before scaling
const kindOf = (f) => f.mime.startsWith("image/") ? "photo" : f.mime.startsWith("video/") ? "film"
  : { "application/pdf": "pdf", "application/json": "data", "text/plain": "pad", "text/markdown": "pad" }[f.mime] || "sheet";

// The same file always lies the same way
const chance = (id, salt) => {
  let n = salt * 7919;
  for (const c of id) n = Math.imul(n ^ c.charCodeAt(0), 16777619);
  n = Math.imul(n ^ (n >>> 15), 2246822507);
  return ((n ^ (n >>> 13)) >>> 0) / 2 ** 31 - 1; // -1 to 1
};

export class Desk {
  constructor(el, tip, onPick) {
    Object.assign(this, { el, tip, onPick, files: [], things: new Map(), moved: new Map(), top: 10 });
    new ResizeObserver(() => this.arrange()).observe(el);
  }

  setFiles(files) {
    this.files = files;
    for (const [id, thing] of this.things) {
      if (!files.some((f) => f.doc_id === id)) { thing.remove(); this.things.delete(id); this.moved.delete(id); }
    }
    files.forEach((f, i) => {
      if (!this.things.has(f.doc_id)) this.things.set(f.doc_id, this.make(f, i));
    });
    this.arrange();
  }

  make(f, i) {
    const add = (parent, tag, className, text = "") => {
      const el = document.createElement(tag);
      Object.assign(el, { className, textContent: text });
      parent.append(el);
      return el;
    };
    const kind = kindOf(f);
    const thing = add(this.el, "button", `thing ${kind}`);
    thing.type = "button";
    thing.setAttribute("aria-label", `Ask only ${f.file_name}`);
    thing.style.setProperty("--wait", `${Math.min(i * 55, 900)}ms`);
    if (f.image_url) {
      const img = add(thing, "img", "");
      Object.assign(img, { src: f.image_url, alt: "", draggable: false });
    } else {
      const [title, ...rest] = f.begins.split("\n");
      add(thing, "b", "", title);
      add(thing, "p", "", rest.join("\n"));
    }
    if (kind === "film" && f.video) add(thing, "i", "", new Date(f.video.duration * 1000).toISOString().slice(14, 19));
    if (kind === "pdf") add(thing, "i", "", "PDF");
    add(thing, "span", "", f.file_name.replace(/\.[a-z0-9]{2,5}$/i, "").replaceAll("_", " "));
    this.drag(thing, f);
    return thing;
  }

  drag(thing, f) {
    let from = null, far = false;
    thing.onpointerdown = (e) => {
      if (e.button) return;
      from = { x: e.clientX, y: e.clientY, at: this.places.get(f.doc_id) };
      far = false;
      thing.setPointerCapture(e.pointerId);
      thing.style.zIndex = ++this.top;
    };
    thing.onpointermove = (e) => {
      this.name(f, thing);
      if (!from || this.row) return;
      const [dx, dy] = [e.clientX - from.x, e.clientY - from.y];
      if (!far && Math.hypot(dx, dy) < 6) return;
      far = true;
      thing.classList.add("held");
      const s = this.size;
      const keep = (v, max) => Math.min(Math.max(v, -W * s * 0.3), max - W * s * 0.6);
      this.moved.set(f.doc_id, { x: keep(from.at.x + dx, this.el.clientWidth), y: keep(from.at.y + dy, this.el.clientHeight) });
      this.arrange();
    };
    thing.onpointerup = thing.onpointercancel = () => { from = null; thing.classList.remove("held"); };
    thing.onclick = () => { if (!far) this.onPick(f); far = false; };
    thing.onpointerleave = () => { this.tip.hidden = true; };
  }

  name(f, thing) {
    this.tip.hidden = false;
    this.tip.textContent = f.file_name;
    const [box, home] = [thing.getBoundingClientRect(), this.el.offsetParent.getBoundingClientRect()];
    const x = Math.min(Math.max(8, box.left - home.left), home.width - this.tip.offsetWidth - 8);
    Object.assign(this.tip.style, { left: `${x}px`, top: `${box.bottom - home.top + 4}px` });
  }

  // On the table: the largest size at which all files fit. In a conversation: one row.
  arrange() {
    const { clientWidth: w, clientHeight: h } = this.el;
    const n = this.files.length;
    this.places = new Map();
    if (!n || !w) return;
    this.row = !this.el.closest(".start");
    let cols = n, rows = 1, size = this.row ? h / H * 0.86 : 1.3;
    if (!this.row) {
      for (; size > 0.5; size -= 0.03) {
        cols = Math.min(n, Math.max(1, Math.floor(w / (W * size + 14))));
        rows = Math.ceil(n / cols);
        if (rows * (H * size + 12) <= h) break;
      }
      rows = Math.min(rows, Math.max(1, Math.floor(h / (H * size + 12))));
    }
    this.size = size;
    const fit = this.row ? Math.floor(w / 22) : cols * rows;
    const step = this.row ? Math.min(W * size + 12, (w - W * size) / Math.max(1, Math.min(n, fit) - 1)) : Math.min(w / cols, W * size * 1.5);
    this.files.forEach((f, i) => {
      const thing = this.things.get(f.doc_id);
      thing.hidden = i >= fit;
      const loose = this.row ? 0.25 : 1;
      const at = (!this.row && this.moved.get(f.doc_id)) || {
        x: this.row ? i * step : (i % cols) * step + (step - W * size) / 2 * (n < cols * 2 ? 0 : 1) + chance(f.doc_id, 1) * 9,
        y: this.row ? h * 0.05 : Math.floor(i / cols) * (h / rows) + (h / rows - H * size) / 2 + chance(f.doc_id, 2) * 7,
      };
      this.places.set(f.doc_id, at);
      const turn = chance(f.doc_id, 3) * 6 * Math.max(loose, 0.5);
      thing.style.transform = `translate(${at.x - (W * (1 - size)) / 2}px, ${at.y - (H * (1 - size)) / 2}px) rotate(${turn}deg) scale(${size})`;
    });
    this.el.dataset.more = n > fit ? `and ${n - fit} more in the list` : "";
  }

  mark(name, ids) {
    this.el.classList.toggle(`has-${name}`, ids.size > 0);
    for (const [id, thing] of this.things) thing.classList.toggle(name, ids.has(id));
  }

  select(id) { this.mark("chosen", new Set(id ? [id] : [])); }
  light(citations) { this.mark("used", new Set(citations.map((c) => c.doc_id))); }
  scan(on) { this.el.classList.toggle("scanning", on); if (on) this.light([]); }

  // Where the thread to a source starts, in page coordinates
  spot(id) {
    const thing = this.things.get(id);
    if (!thing || thing.hidden) return null;
    const [table, at] = [this.el.getBoundingClientRect(), this.places.get(id)]; // where it is going, not where it is
    return { x: table.left + at.x + (W * this.size) / 2, y: table.top + at.y + H * this.size * 0.25 };
  }
}
