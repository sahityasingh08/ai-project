import { Board } from "/assets/board.js";
import * as drive from "/assets/drive.js";
import { beam, middle } from "/assets/sparks.js";

const $ = (id) => document.getElementById(id);
let files = [];
let removed = []; // files that were taken out by hand
let onlyFile = null; // the file that questions are limited to

// Text always goes in through textContent, so a document cannot add HTML to the page
function add(parent, tag, text = "", className = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  if (className) el.className = className;
  if (tag === "button") el.type = "button";
  parent.append(el);
  return el;
}

async function call(url, options) {
  const response = await fetch(url, options).catch(() => {
    throw new Error("Can't reach the server. Check that the app is running.");
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Check the server log.");
  }
  return data;
}

// ---------- Files ----------

const ICONS = {
  "application/pdf": "pdf",
  "application/vnd.google-apps.folder": "folder",
  "application/vnd.google-apps.document": "doc",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "word",
};

const isImage = (mime = "") => mime.startsWith("image/");
const isVideo = (mime = "") => mime.startsWith("video/");
const clock = (s) => new Date(s * 1000).toISOString().slice(s < 600 ? 15 : s < 3600 ? 14 : 11, 19);

function addIcon(parent, mime) {
  const img = add(parent, "img", "", "icon");
  img.src = `/assets/${ICONS[mime] || (isImage(mime) ? "picture" : isVideo(mime) ? "video" : "text")}.svg`;
  img.alt = "";
}

function addThumb(parent, src) {
  const img = add(parent, "img", "", "thumb");
  Object.assign(img, { src, alt: "", loading: "lazy", referrerPolicy: "no-referrer" });
  return img;
}

const nice = (name) => {
  const text = name.replace(/\.[a-z0-9]{2,5}$/i, "").replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
};

const board = new Board($("board"), $("tip"), (file) => limitTo(file.doc_id === onlyFile?.doc_id ? null : file));

async function loadFiles() {
  const [fresh, out] = await Promise.all([call("/documents"), call("/documents/removed")]);
  if (files.length && JSON.stringify([fresh, out]) === JSON.stringify([files, removed])) return;
  [files, removed] = [fresh, out];
  const usable = files.filter((f) => f.status === "indexed");
  onlyFile = usable.find((f) => f.doc_id === onlyFile?.doc_id) || null;
  const empty = !usable.length;
  $("title").textContent = empty ? "Add your first files" : "What do you need to know?";
  $("hint").textContent = empty
    ? "Choose documents, images, videos or whole folders from Google Drive, then ask anything about them."
    : `${usable.length} ${usable.length === 1 ? "file" : "files"}, ${usable.reduce((n, f) => n + f.chunks, 0)} pieces of text. Each light is one piece.`;
  $("empty-add").hidden = $("art").hidden = !empty;
  $("form").hidden = empty;
  $("search").hidden = $("kinds").hidden = files.length < 8; // a short list needs no search
  if (!$("status").textContent && files.length) $("status").textContent = `${usable.length} files ready`;
  board.setFiles(usable);
  showFiles();
  showScope();
}

let shownKind = "All";
const isKind = {
  All: () => true, Docs: (f) => !isImage(f.mime) && !isVideo(f.mime), Images: (f) => isImage(f.mime), Videos: (f) => isVideo(f.mime),
};

function showFiles() {
  $("kinds").replaceChildren();
  for (const kind of Object.keys(isKind)) {
    const count = files.filter(isKind[kind]).length;
    if (!count && kind !== shownKind) continue;
    const button = add($("kinds"), "button", `${kind} ${count}`);
    button.setAttribute("aria-pressed", kind === shownKind);
    button.onclick = () => { shownKind = kind; showFiles(); };
  }
  const wanted = $("filter").value.trim().toLowerCase();
  const shown = files.filter(isKind[shownKind]).filter((f) => `${f.folder}/${f.file_name}`.toLowerCase().includes(wanted));
  $("files").replaceChildren();
  if (!shown.length) add($("files"), "p", files.length ? "No file matches." : "No files yet.", "none");
  const works = shown.filter((f) => f.status === "indexed");
  for (const folder of new Set(works.map((f) => f.folder))) {
    add($("files"), "h3", (folder || "Main folder").replaceAll("_", " "));
    for (const file of works.filter((f) => f.folder === folder)) {
      const line = add($("files"), "div", "", "line");
      const row = add(line, "button", "", "file");
      if (file.image_url) addThumb(row, file.image_url);
      else addIcon(row, file.mime);
      add(row, "span", file.file_name).title = file.file_name;
      row.setAttribute("aria-pressed", file.doc_id === onlyFile?.doc_id);
      row.onclick = () => limitTo(file.doc_id === onlyFile?.doc_id ? null : file);
      addRemove(line, file);
    }
  }
  showUnread(shown.filter((f) => f.status !== "indexed"), wanted);
  showRemoved();
}

function showUnread(unread, wanted) {
  if (!unread.length) return;
  const group = add($("files"), "details");
  group.open = Boolean(wanted);
  add(group, "summary", unread.length === 1 ? "1 file could not be read" : `${unread.length} files could not be read`);
  for (const file of unread) {
    const line = add(group, "div", "", "line");
    const row = add(line, "div", "", "file");
    addRemove(line, file);
    addIcon(row, file.mime);
    const name = add(row, "span", file.file_name);
    name.title = file.file_name;
    add(name, "small", file.reason);
  }
}

// ---------- Taking files out, and putting them back ----------

function addRemove(line, file) {
  const button = add(line, "button", "", "remove");
  button.innerHTML = '<svg><use href="#i-close"/></svg>';
  button.title = "Remove from the app. The file stays in Google Drive.";
  button.setAttribute("aria-label", `Remove ${file.file_name} from the app`);
  button.onclick = () => removeFile(file);
}

async function removeFile(file) {
  try {
    await call(`/documents/${encodeURIComponent(file.doc_id)}`, { method: "DELETE" });
    picked = picked.filter((p) => p.id !== file.doc_id);
    syncedIds.delete(file.doc_id);
    saveDraft();
    if (onlyFile?.doc_id === file.doc_id) onlyFile = null;
    await loadFiles();
    $("status").textContent = `Removed ${file.file_name}. It is still in Google Drive.`;
  } catch (error) {
    $("status").textContent = error.message;
  }
}

async function putBack(file) {
  try {
    await call(`/documents/${encodeURIComponent(file.id)}/restore`, { method: "POST" });
    await loadFiles();
    if (config.folder_sync) await followSync(() => call("/sync-drive", { method: "POST" }));
    if (!files.some((f) => f.doc_id === file.id)) {
      $("status").textContent = `${file.name} comes back the next time you sync your selected files.`;
    }
  } catch (error) {
    $("status").textContent = error.message;
  }
}

function showRemoved() {
  if (!removed.length) return;
  const group = add($("files"), "details");
  add(group, "summary", removed.length === 1 ? "1 removed file" : `${removed.length} removed files`);
  for (const file of removed) {
    const row = add(group, "div", "", "file");
    addIcon(row, file.mime);
    add(row, "span", file.name).title = file.name;
    const back = add(row, "button", "Put back", "link");
    back.setAttribute("aria-label", `Put back ${file.name}`);
    back.onclick = () => putBack(file);
  }
}

function showScope() {
  board.select(onlyFile?.doc_id);
  $("scope").hidden = !onlyFile;
  $("scope").replaceChildren();
  $("query").placeholder = !onlyFile ? "Ask a question"
    : onlyFile.video ? "What is said in this video?"
    : onlyFile.image ? "What does this image show?" : `Ask about ${nice(onlyFile.file_name)}`;
  if (!onlyFile) return;
  if (onlyFile.image_url) addThumb($("scope"), onlyFile.image_url);
  else addIcon($("scope"), onlyFile.mime);
  add($("scope"), "span", `Asking only ${onlyFile.file_name}`);
  add($("scope"), "button", "Ask all files", "link").onclick = () => limitTo(null);
}

function limitTo(file) {
  onlyFile = file;
  showScope();
  showFiles();
  showSidebar(false);
  $("query").focus();
}

function showSidebar(open) {
  document.body.classList.toggle("files", open);
  $("shade").hidden = !open;
}

$("filter").oninput = showFiles;
$("open-sidebar").onclick = () => { showSidebar(true); $("close-sidebar").focus(); };
$("close-sidebar").onclick = $("shade").onclick = () => showSidebar(false);

// The numbers of the running or the last sync, as the server counted them
let counted = {};

function showNumbers(job) {
  const p = job.progress;
  const sum = (step) => ["documents", "images", "videos"].reduce((n, kind) => n + (p[`${kind}_${step}`] || 0), 0);
  const running = job.status === "running";
  const day = new Date(job.finished_at || job.started_at);
  $("numbers").hidden = false;
  $("numbers").classList.toggle("running", running);
  $("numbers-title").textContent = running ? "Syncing now"
    : `${job.error ? "Last sync failed" : "Last sync"}, ${day.toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}`;
  $("numbers-bar").hidden = !running;
  $("numbers-bar").max = p.files_found || 1;
  if (p.files_found) $("numbers-bar").value = (p.unchanged || 0) + sum("processed") + (p.failures || 0);
  else $("numbers-bar").removeAttribute("value");
  const rows = {
    Found: p.files_found, Unchanged: p.unchanged, Downloaded: sum("downloaded"),
    Processed: sum("processed"), "Text pieces": p.chunks_created, Problems: p.failures,
  };
  $("numbers-list").replaceChildren();
  for (const [label, value] of Object.entries(rows)) {
    const pair = add($("numbers-list"), "div");
    add(pair, "dt", label);
    const number = add(pair, "dd", String(value || 0), label === "Problems" && value ? "bad" : "");
    if (label in counted && counted[label] !== value) number.classList.add("changed");
  }
  counted = rows;
}

// Starts a sync, reports every step, and gives a sentence about the result
async function runSync(start, onProgress = () => {}) {
  let job = await start();
  while (job.status === "running") {
    showNumbers(job);
    onProgress(job.progress);
    await new Promise((done) => setTimeout(done, 700));
    job = await call(`/sync-drive/${job.job_id}`);
    await loadFiles().catch(() => {}); // new files light up as soon as they are ready
  }
  showNumbers(job);
  onProgress(job.progress);
  if (job.error) throw new Error(job.error);
  await loadFiles();
  const changes = ["added", "updated", "renamed", "deleted", "skipped", "failed"]
    .filter((k) => job.result[k]).map((k) => `${job.result[k]} ${k}`);
  return changes.length ? `Synced: ${changes.join(", ")}` : "Synced. Nothing has changed.";
}

$("sync").onclick = () => followSync(() => call("/sync-drive", { method: "POST" }));

async function followSync(start) {
  $("sync").disabled = true;
  $("sync").classList.add("turning");
  $("status").textContent = "Syncing…";
  $("status").textContent = await runSync(start).catch((e) => e.message);
  $("sync").classList.remove("turning");
  $("sync").disabled = false;
}

// ---------- Google Drive ----------

let config;
let picked = [];           // what is in the list
let syncedIds = new Set(); // what the server has from the last sync of this list
let busy = false;

const KINDS = {
  "application/pdf": "PDF", "application/vnd.google-apps.document": "Google Doc", "text/plain": "Text",
  "text/markdown": "Markdown", "application/json": "JSON", "application/vnd.google-apps.folder": "Folder and everything in it",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word",
};
const kind = (mime) => KINDS[mime] || (isImage(mime) ? `${mime.slice(6).toUpperCase()} image` : isVideo(mime) ? "Video" : "Not supported");
const size = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);

// A reload must not lose files that were picked but not synced yet
const DRAFT = "picked files";
const draft = JSON.parse(sessionStorage.getItem(DRAFT) || "[]");
const saveDraft = () => sessionStorage.setItem(DRAFT, JSON.stringify(picked.map(({ thumb, ...item }) => item)));

function showPicked() {
  saveDraft();
  const online = drive.connected();
  const removed = [...syncedIds].some((id) => !picked.some((p) => p.id === id));
  $("connection").textContent = !config.picker_ready
    ? "The file picker is not set up yet. Add GOOGLE_CLIENT_ID and GOOGLE_API_KEY to .env (see the README), then restart the app."
    : online ? "Connected to Google Drive. Only the files in this list are read."
    : "Not connected. Sign in to browse your Drive and pick files, images or whole folders.";
  $("pick").textContent = !online ? "Connect Google Drive" : picked.length ? "Select more files" : "Select files";
  $("pick").className = online && picked.length ? "link" : "main";
  $("pick").disabled = busy || !config.picker_ready;
  $("sync-picked").hidden = !picked.length && !removed;
  $("sync-picked").textContent = picked.length ? "Sync selected files" : "Remove them from the app";
  $("sync-picked").disabled = busy;
  $("clear-picked").hidden = !picked.length;
  $("clear-picked").disabled = busy;
  $("disconnect").hidden = !online;
  $("drive-art").hidden = picked.length > 0;

  $("picked").replaceChildren();
  for (const item of picked) {
    const row = add($("picked"), "li");
    const file = files.find((f) => f.doc_id === item.id);
    if (file?.image_url || item.thumb) addThumb(row, file?.image_url || item.thumb);
    else addIcon(row, item.mime);
    const text = add(row, "div", item.name);
    const state = syncedIds.has(item.id) ? (file && file.status !== "indexed" ? file.reason : "Synced") : "Not synced yet";
    add(text, "small", [kind(item.mime), item.size && size(item.size), state].filter(Boolean).join(", "));
    add(text, "small", `ID ${item.id}`);
    const remove = add(row, "button", "Remove", "link");
    remove.type = "button";
    remove.disabled = busy;
    remove.setAttribute("aria-label", `Remove ${item.name}`);
    remove.onclick = () => { picked = picked.filter((p) => p !== item); showPicked(); };
  }
}

const say = (text) => { $("drive-status").textContent = text; };

$("open-drive").onclick = $("empty-add").onclick = () => { showPicked(); $("drive").showModal(); };
$("close-drive").onclick = () => $("drive").close();
$("clear-picked").onclick = () => { picked = []; showPicked(); };
$("disconnect").onclick = () => { drive.disconnect(); showPicked(); };

$("pick").onclick = async () => {
  say("");
  try {
    await drive.connect();
    $("drive").close(); // Google's window would open behind the dialog
    const chosen = await drive.pick();
    const fresh = chosen.filter((c) => !picked.some((p) => p.id === c.id));
    picked = [...picked, ...fresh];
    for (const item of fresh.filter((c) => isImage(c.mime) || isVideo(c.mime))) {
      drive.thumbnail(item.id).then((src) => { if (src) { item.thumb = src; showPicked(); } });
    }
  } catch (error) {
    say(error.message);
  }
  showPicked();
  if (!$("drive").open) $("drive").showModal();
};

const COUNTS = {
  files_found: "Files selected", failures: "Problems",
  documents_downloaded: "Documents downloaded", documents_processed: "Documents processed",
  images_downloaded: "Images downloaded", images_processed: "Images processed",
  videos_downloaded: "Videos downloaded", videos_processed: "Videos processed",
  chunks_created: "Chunks created", embeddings_generated: "Embeddings generated",
};

function showProgress(progress) {
  $("counts").replaceChildren();
  for (const [key, label] of Object.entries(COUNTS)) {
    add($("counts"), "dt", label);
    add($("counts"), "dd", String(progress[key] ?? 0));
  }
}

$("sync-picked").onclick = async () => {
  busy = true;
  say("Syncing. A new image takes several seconds, a new video a few minutes.");
  $("progress").hidden = false;
  $("bar").removeAttribute("value");
  showProgress({});
  showPicked();
  const ids = picked.map((p) => p.id);
  try {
    const token = ids.length ? await drive.connect() : "";
    const message = await runSync(() => call("/drive/sync", {
      method: "POST",
      headers: { "content-type": "application/json", "x-drive-token": token },
      body: JSON.stringify({ file_ids: ids }),
    }), showProgress);
    await loadPicked();
    say(message);
  } catch (error) {
    say(error.message);
  }
  $("bar").value = 1;
  busy = false;
  showPicked();
};

async function loadPicked() {
  const thumbs = new Map(picked.map((p) => [p.id, p.thumb]));
  picked = (await call("/drive/selection")).map((p) => ({ ...p, thumb: thumbs.get(p.id) }));
  syncedIds = new Set(picked.map((p) => p.id));
}

// ---------- Sources ----------

const wordsIn = (text) => text.toLowerCase().replace(/(\d),(?=\d)/g, "$1").match(/[a-z0-9]+/g) || [];

// Marks the parts of the source whose words also appear in the answer
function showExcerpt(parent, text, answer) {
  const answered = new Set(wordsIn(answer));
  const excerpt = add(parent, "div", "", "excerpt");
  for (const line of text.split("\n").slice(1).filter(Boolean)) {
    if (/^[^.:]{1,60}:$/.test(line)) { // a heading inside a short document
      add(excerpt, "p", line.slice(0, -1), "label");
      continue;
    }
    const p = add(excerpt, "p");
    for (const part of line.split(/(?<=[.;]) /)) {
      const words = wordsIn(part);
      const shared = words.filter((w) => answered.has(w)).length;
      const sameNumbers = words.every((w) => answered.has(w) || !/^\d+$/.test(w));
      const matches = words.length > 2 && sameNumbers && shared / words.length >= 0.6;
      add(p, matches ? "mark" : "span", part);
      p.append(" ");
    }
  }
  if (!excerpt.children.length) add(excerpt, "p", text);
}

let openedBy = null; // the button that opened the panel

function openSource(source, answer, button) {
  if (openedBy === button) return closeSource();
  openedBy?.setAttribute("aria-pressed", false);
  openedBy = button;
  button.setAttribute("aria-pressed", true);
  $("panel-title").textContent = source.file_name;
  const body = $("panel-body");
  body.replaceChildren();
  body.scrollTop = 0;
  const { image, video, image_url: poster } = files.find((f) => f.doc_id === source.doc_id) || {};
  const size = image ? `${image.width} × ${image.height} pixels` : video && `${clock(video.duration)} long`;
  const where = [source.folder.replaceAll("_", " "), source.section, source.page && `Page ${source.page}`, size];
  add(body, "p", where.filter(Boolean).join(", "), "where");
  if (source.type === "image") {
    const link = Object.assign(add(body, "a", "", "big"), { href: source.image_url, target: "_blank" });
    Object.assign(add(link, "img"), { src: source.image_url, alt: `Preview of ${source.file_name}` });
    if (image) {
      add(body, "p", image.description);
      if (image.ocr_text) {
        add(body, "h3", "Text in the image");
        add(body, "p", image.ocr_text, "seen");
      }
    }
  } else if (source.type === "video") {
    showVideo(body, source, video, poster);
    showExcerpt(body, source.text, answer);
    if (video?.transcript.length) showTranscript(body, video.transcript);
  } else {
    showExcerpt(body, source.text, answer);
  }
  if (source.link.startsWith("https://")) {
    Object.assign(add(body, "a", "Open in Google Drive", "drive-link"), { href: source.link, target: "_blank", rel: "noopener" });
  }
  $("panel").hidden = false;
  document.body.classList.add("with-source");
}

// Starts at the moment the answer comes from
function showVideo(body, source, about, poster) {
  const player = add(body, "video");
  Object.assign(player, { controls: true, preload: "metadata", playsInline: true, src: source.video_url });
  if (poster && !source.time) player.poster = poster;
  player.onloadedmetadata = () => { player.currentTime = source.time || 0; };
  player.onerror = () => player.replaceWith(Object.assign(document.createElement("p"), {
    className: "where", textContent: "This browser can't play this kind of video.",
  }));
}

function showTranscript(body, lines) {
  add(body, "h3", "Everything said");
  const list = add(body, "ol", "", "said");
  for (const [start, , text] of lines) {
    const row = add(list, "li");
    const time = add(row, "button", clock(start), "link");
    time.setAttribute("aria-label", `Play from ${clock(start)}`);
    time.onclick = () => {
      const player = body.querySelector("video");
      if (player) { player.currentTime = start; player.play(); }
    };
    add(row, "span", text);
  }
}

function closeSource() {
  openedBy?.setAttribute("aria-pressed", false);
  openedBy?.focus();
  openedBy = null;
  $("panel").hidden = true;
  $("panel-body").replaceChildren(); // stops a playing video
  document.body.classList.remove("with-source");
}

$("close-panel").onclick = closeSource;
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || $("drive").open) return;
  if (document.body.classList.contains("files")) showSidebar(false);
  else if (!$("panel").hidden) closeSource();
});

function showSources(entry, result) {
  const pictures = result.citations.filter((c) => c.type === "image");
  if (pictures.length) {
    const grid = add(entry, "div", "", "pictures");
    for (const source of pictures) {
      const button = add(grid, "button");
      Object.assign(add(button, "img"), { src: source.image_url, alt: `Open ${source.file_name}` });
      button.onclick = () => openSource(source, result.answer, button);
    }
  }
  const row = add(entry, "div", "", "sources");
  for (const source of result.citations) {
    const button = add(row, "button", "", "source");
    addIcon(button, files.find((f) => f.doc_id === source.doc_id)?.mime);
    add(button, "span", source.file_name);
    if (source.page) add(button, "small", `page ${source.page}`);
    if (source.time !== null) add(button, "small", `at ${clock(source.time)}`);
    button.onclick = () => openSource(source, result.answer, button);
  }
  const copy = add(row, "button", "", "icon-button");
  copy.innerHTML = '<svg><use href="#i-copy"/></svg>';
  copy.title = "Copy answer";
  copy.setAttribute("aria-label", "Copy answer");
  copy.onclick = async () => {
    await navigator.clipboard.writeText(`${result.answer}\n\nSources: ${result.sources.join(", ")}`);
    copy.title = "Copied";
    copy.style.color = "var(--neon)";
    setTimeout(() => { copy.title = "Copy answer"; copy.style.color = ""; }, 1500);
  };
}

// ---------- Questions ----------

async function ask(query) {
  $("send").disabled = true;
  $("form").classList.add("searching");
  $("welcome").hidden = true;
  document.querySelector("main").classList.remove("start");
  fitQuery();
  $("new-chat").hidden = false;
  const question = add($("messages"), "p", query, "question");
  const entry = add($("messages"), "div", "", "answer");
  const reply = add(entry, "p", "Searching your files", "reply waiting");
  let wires = [];
  const [button, wall] = [middle($("send")), middle($("board"))];
  beam([{ x: button.x, y: button.top }, { x: button.x, y: wall.bottom }], { time: 450 });
  board.scan(true);
  question.scrollIntoView({ block: "start" });
  try {
    const body = { query };
    if (onlyFile) body.filters = { doc_ids: [onlyFile.doc_id], include_archived: true };
    const result = await call("/ask", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    // The words light up one after another, then turn white
    reply.replaceChildren();
    result.answer.split(/(?<=\s)/).forEach((word, i) => { add(reply, "span", word).style.animationDelay = `${Math.min(i * 22, 1400)}ms`; });
    if (!result.found) add(entry, "img", "", "nothing").src = "/assets/nothing.svg";
    board.light(result.citations);
    reply.className = "reply";
    if (result.citations.length) showSources(entry, result);
    wires = result.citations;
  } catch (error) {
    reply.textContent = error.message;
    reply.className = "reply problem";
  }
  board.scan(false);
  $("form").classList.remove("searching");
  $("send").disabled = false;
  question.scrollIntoView({ block: "start" });
  // A wire of light from each piece to its source below the answer
  const buttons = entry.querySelectorAll(".source");
  wires.forEach((c, i) => {
    const [from, to] = [board.spot(c.doc_id, c.chunk), middle(buttons[i])];
    if (!from || to.bottom > innerHeight) return;
    // beside the text and below the sources, so it never crosses a word
    const [under, side, low] = [middle($("board")).bottom + 8, middle(entry).left - 12, to.bottom + 10];
    beam([from, { x: from.x, y: under }, { x: side, y: under }, { x: side, y: low }, { x: to.x, y: low }, { x: to.x, y: to.bottom }],
      { time: 900, delay: i * 160, onArrive: () => buttons[i].classList.add("arrived") });
  });
}

$("new-chat").onclick = () => {
  if ($("send").disabled) return; // an answer is on its way
  $("messages").replaceChildren();
  board.light([]);
  if (!$("panel").hidden) { openedBy = null; closeSource(); }
  $("new-chat").hidden = true;
  $("welcome").hidden = false;
  document.querySelector("main").classList.add("start");
  fitQuery();
  limitTo(null);
};

function fitQuery() {
  $("query").style.height = "auto";
  $("query").style.height = `${$("query").scrollHeight}px`;
}

$("query").oninput = fitQuery;
$("query").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("form").requestSubmit();
  }
};

$("form").onsubmit = (event) => {
  event.preventDefault();
  const query = $("query").value.trim();
  if (query.length < 2 || $("send").disabled) return;
  $("query").value = "";
  fitQuery();
  ask(query);
};

try {
  config = await call("/drive/config");
  $("sync").hidden = !config.folder_sync;
  if (config.picker_ready) drive.prepare(config);
  await loadFiles();
  await loadPicked();
  const last = await call("/sync-drive/latest");
  if (last?.status === "running") followSync(async () => last); // started before a reload
  else if (last) showNumbers(last);
  picked.push(...draft.filter((d) => !syncedIds.has(d.id)));
} catch (error) {
  $("status").textContent = error.message;
}
