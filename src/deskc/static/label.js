// Runs the `label` blocks of a document page: one item at a time, a number key saves at once.
// The page never writes a file. It sends the item id and the label id to the board, which sends
// them to the hub, and the hub checks both against the document.
(() => {
const alone = parent === window;  // opened on its own: there is no board to save the answer
const known = window.deskcLabels || {};
const MAX_MS = 30000;             // a long pause is not thinking time
const blocks = [];
let active = null;

const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
};

function start(root) {
  const cfg = JSON.parse(root.dataset.label);
  const b = { root, cfg, guideOpen: true, rows: [], ans: new Map(), history: [], viewing: null, clock: null, note: "", bad: false };
  try {
    b.rows = window.deskcData(cfg.data);
  } catch (error) {
    root.replaceChildren(el("p", "deskc-label-error", `Label: ${error.message}`));
    return;
  }
  for (const [id, a] of Object.entries(known[cfg.id] || {})) b.ans.set(id, a);
  root.tabIndex = 0;
  root.addEventListener("focusin", () => { active = b; });
  root.addEventListener("pointerdown", () => { active = b; root.focus(); });
  blocks.push(b);
  render(b);
}

const rowId = (row) => String(row.id);
const firstLeft = (b) => b.rows.find((r) => !b.ans.has(rowId(r)));
const shown = (b) => (b.viewing !== null ? b.rows.find((r) => rowId(r) === b.viewing) : firstLeft(b));
const counts = (b) => {
  let done = 0, skipped = 0;
  for (const a of b.ans.values()) a.a === "skip" ? skipped++ : done++;
  return { done, skipped, left: b.rows.length - done - skipped };
};

function render(b) {
  const row = shown(b);
  const c = counts(b);
  const root = b.root;
  const head = el("div", "dl-head");
  head.append(el("span", "", b.cfg.title || b.cfg.task), el("span", "dl-count", `${c.done} done, ${c.skipped} skipped, ${c.left} left`));
  const bar = el("div", "dl-bar");
  const fill = el("div", "dl-fill");
  fill.style.width = `${Math.round(((c.done + c.skipped) / b.rows.length) * 100)}%`;
  bar.setAttribute("role", "progressbar");
  bar.setAttribute("aria-valuemin", "0");
  bar.setAttribute("aria-valuemax", String(b.rows.length));
  bar.setAttribute("aria-valuenow", String(c.done + c.skipped));
  bar.append(fill);
  const body = el("div", "dl-body");
  const main = el("div", "dl-main");
  if (row) {
    const here = b.ans.get(rowId(row));
    const text = el("p", "dl-item", String(row[b.cfg.show] ?? ""));
    text.setAttribute("aria-live", "polite");
    const buttons = el("div", "dl-buttons");
    b.cfg.labels.forEach((label, i) => {
      const button = el("button");
      button.type = "button";
      button.setAttribute("aria-pressed", String(here?.l === label.id));
      button.append(el("b", "", String(i + 1)), label.name);
      button.addEventListener("click", () => { active = b; choose(b, i); });
      buttons.append(button);
    });
    const skip = el("button", "dl-skip");
    skip.type = "button";
    skip.setAttribute("aria-pressed", String(here?.a === "skip"));
    skip.append(el("b", "", "S"), "Skip");
    skip.addEventListener("click", () => { active = b; skipItem(b); });
    buttons.append(skip);
    main.append(text, buttons);
    startClock(b, rowId(row));
  } else {
    b.clock = null;
    main.append(el("p", "dl-item", `Every item has an answer: ${c.done} labeled. Press Z to undo the last one.`));
  }
  body.append(main);
  if (b.cfg.guidelines) {
    const guide = el("details", "dl-guide");
    guide.open = b.guideOpen;
    guide.addEventListener("toggle", () => { b.guideOpen = guide.open; });
    guide.append(el("summary", "", "Guidelines (G)"), el("div", "", b.cfg.guidelines));
    body.append(guide);
  }
  const keys = row ? `Keys 1 to ${b.cfg.labels.length} save and move on. S skips. Z undoes.` : "";
  const note = el("p", `dl-note${b.bad ? " dl-bad" : ""}`);
  note.append(b.note || (alone ? "Open this document on the board to save answers." : keys));
  if (!alone && b.ans.size) {
    const stop = el("button", "dl-stop", "Done for now");
    stop.type = "button";
    stop.addEventListener("click", () => { active = b; pause(b); });
    note.append(stop);
  }
  root.replaceChildren(head, bar, body, note);
}

// Time the item has been visible: it restarts when another item is shown, not on a redraw of the
// same item, and it stops while the tab is hidden.
function startClock(b, item) {
  if (b.clock?.item === item) return;
  b.clock = { item, spent: 0, since: document.visibilityState === "hidden" ? null : performance.now() };
}

function spent(b) {
  const c = b.clock;
  return c ? c.spent + (c.since === null ? 0 : performance.now() - c.since) : 0;
}

document.addEventListener("visibilitychange", () => {
  for (const b of blocks) {
    const c = b.clock;
    if (!c) continue;
    if (document.visibilityState === "hidden") {
      if (c.since !== null) { c.spent += performance.now() - c.since; c.since = null; }
    } else if (c.since === null) c.since = performance.now();
  }
});

function send(b, item, answer, label) {
  if (alone) return;
  const ms = Math.min(MAX_MS, Math.round(spent(b)));
  parent.postMessage({ deskc: "label", block: b.cfg.id, item, answer, label, ms }, "*");
}

function choose(b, index) {
  const row = shown(b);
  const label = b.cfg.labels[index];
  if (!row || !label) return;
  const item = rowId(row);
  send(b, item, "accept", label.id);
  b.prev = b.prev || new Map();
  b.prev.set(item, b.ans.get(item));
  b.ans.set(item, { a: "accept", l: label.id, at: new Date().toISOString() });
  b.history.push(item);
  b.viewing = null;
  b.note = "";
  b.bad = false;
  render(b);
}

function skipItem(b) {
  const row = shown(b);
  if (!row) return;
  const item = rowId(row);
  send(b, item, "skip", null);
  b.prev = b.prev || new Map();
  b.prev.set(item, b.ans.get(item));
  b.ans.set(item, { a: "skip", l: null, at: new Date().toISOString() });
  b.history.push(item);
  b.viewing = null;
  b.note = "";
  b.bad = false;
  render(b);
}

function pause(b) {
  send(b, "-", "pause", null);
  b.note = "Saved. Your place is kept: come back and it resumes.";
  b.bad = false;
  render(b);
}

function undo(b) {
  let item = b.history.pop();
  if (item === undefined) {  // after a reload: the answer written last
    let at = "";
    for (const [id, a] of b.ans) if (a.at >= at) { at = a.at; item = id; }
  }
  if (item === undefined || !b.ans.has(item)) return;
  send(b, item, "undo", null);
  b.viewing = item;
  b.note = "";
  b.bad = false;
  render(b);
}

function press(key) {
  const b = active || blocks[0];
  if (!b) return false;
  if (/^[1-9]$/.test(key)) { if (+key <= b.cfg.labels.length) choose(b, +key - 1); return true; }
  if (key === "z" || key === "Z") { undo(b); return true; }
  if (key === "s" || key === "S") { skipItem(b); return true; }
  if (key === "g" || key === "G") { b.guideOpen = !b.guideOpen; render(b); return true; }
  return false;
}

addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || !blocks.length) return;
  if (e.target.closest?.("input, textarea, select, [contenteditable]")) return;
  if (press(e.key)) { e.preventDefault(); e.stopPropagation(); }
}, true);

addEventListener("message", (e) => {
  if (e.source !== parent || !e.data) return;
  if (e.data.deskc === "labelkey") { press(String(e.data.key)); return; }
  if (e.data.deskc !== "labeled") return;
  const b = blocks.find((x) => x.cfg.id === e.data.block);
  if (!b) return;
  const item = e.data.item;
  if (e.data.ok && e.data.answer === "pause") return;
  if (e.data.ok) {
    if (e.data.state) b.ans.set(item, e.data.state); else b.ans.delete(item);
    if (e.data.answer !== "undo") b.prev?.delete(item);
  } else if (e.data.answer === "pause") {
    b.note = String(e.data.message || "Not saved.").slice(0, 200);
    b.bad = true;
  } else {
    const before = e.data.answer === "undo" ? b.ans.get(item) : b.prev?.get(item);
    if (e.data.answer !== "undo") { if (before) b.ans.set(item, before); else b.ans.delete(item); }
    b.viewing = item;
    b.note = String(e.data.message || "Not saved.").slice(0, 200);
    b.bad = true;
  }
  render(b);
});

for (const root of document.querySelectorAll(".deskc-label")) start(root);
if (blocks.length) {
  blocks[0].root.focus({ preventScroll: true });
  active = blocks[0];
  addEventListener("load", () => parent.postMessage({ deskc: "labeling" }, "*"));
}
})();
