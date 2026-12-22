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


// ---------- search over a large taxonomy ----------
// Order of the results: the name is the text, then it starts with it, then every word of the text
// starts a word of the name, then an alias says it, then a word of a parent does, then a small typo.
const RESULTS = 30;
const RECENTS = 8;
const norm = (text) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const wordsOf = (normal) => normal.split(/[^a-z0-9]+/).filter(Boolean);
const startsWords = (tokens, words) => tokens.every((t) => words.some((w) => w.startsWith(t)));

// At most `max` edits apart? Early exit keeps a miss cheap.
function near(a, b, max) {
  if (Math.abs(a.length - b.length) > max) return false;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const row = [i];
    let low = i;
    for (let j = 1; j <= b.length; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let d = Math.min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + cost);
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d = Math.min(d, prev[j - 2] + 1);
      row.push(d);
      if (d < low) low = d;
    }
    if (low > max) return false;
    prev = row;
  }
  return prev[b.length] <= max;
}

function buildIndex(scheme) {
  const byId = new Map();
  for (const l of scheme.labels) byId.set(l.id, l);
  const trail = (l) => {  // the names above a label, the top one first
    const names = [];
    const seen = new Set([l.id]);
    for (let p = byId.get(l.parent); p && !seen.has(p.id); p = byId.get(p.parent)) { names.unshift(p.name); seen.add(p.id); }
    return names;
  };
  const entries = scheme.labels.map((l) => {
    const above = trail(l);
    const nameN = norm(l.name);
    const aliases = (l.aliases || []).map((text) => { const n = norm(text); return { text, n, words: wordsOf(n) }; });
    return {
      id: l.id, name: l.name, dep: l.deprecated === true, path: above.join(" > "), nameN, words: wordsOf(nameN), aliases,
      above: wordsOf(norm(above.join(" "))),
    };
  });
  return { entries, byId: new Map(entries.map((e) => [e.id, e])) };
}

// The best match of one entry for the text: [tier, alias that matched or ""], or null.
function match(e, q, tokens, typo) {
  if (e.nameN === q) return [1, ""];
  if (e.nameN.startsWith(q)) return [2, ""];
  if (startsWords(tokens, e.words)) return [3, ""];
  for (const a of e.aliases) if (a.n === q || a.n.startsWith(q) || startsWords(tokens, a.words)) return [4, a.text];
  if (startsWords(tokens, [...e.words, ...e.above])) return [5, ""];
  if (!typo) return null;
  const close = (words) => tokens.every((t) => t.length >= 3 && words.some((w) => near(t, w, t.length >= 7 ? 2 : 1)));
  if (close(e.words)) return [6, ""];
  for (const a of e.aliases) if (close(a.words)) return [6, a.text];
  return null;
}

// Entries for the text, best first, at most `limit`. `recent` is a list of label ids, newest first.
function search(index, text, recent, limit = RESULTS) {
  const q = norm(text).trim();
  const tokens = wordsOf(q);
  if (!tokens.length) return [];
  const rank = new Map(recent.map((id, i) => [id, i]));
  const found = [];
  for (const typo of [false, true]) {
    for (const e of index.entries) {
      if (e.dep) continue;
      const m = match(e, q, tokens, typo);
      if (m && (typo ? m[0] === 6 : m[0] < 6)) found.push({ e, tier: m[0], alias: m[1] });
    }
    if (found.length >= 8) break;  // a typo is only tried when little matched
  }
  found.sort((x, y) =>
    x.tier - y.tier
    || (rank.get(x.e.id) ?? 99) - (rank.get(y.e.id) ?? 99)
    || x.e.nameN.length - y.e.nameN.length
    || (x.e.nameN < y.e.nameN ? -1 : 1));
  return found.slice(0, limit);
}

// The search box and its results. The input is made once and kept, so a redraw never loses the
// text a person has typed.
function makeSearch(b) {
  const input = el("input", "dl-search");
  input.type = "search";
  input.placeholder = "Type a category or a word for it";
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-label", "Category");
  input.autocomplete = "off";
  input.spellcheck = false;
  const list = el("ul", "dl-results");
  list.id = `dl-results-${blocks.length}`;
  list.setAttribute("role", "listbox");
  input.setAttribute("aria-controls", list.id);
  b.input = input;
  b.list = list;
  input.addEventListener("input", () => { b.q = input.value; b.sel = 0; showResults(b); });
  input.addEventListener("keydown", (e) => {
    active = b;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const n = b.results.length;
      if (n) b.sel = (b.sel + (e.key === "ArrowDown" ? 1 : n - 1)) % n;
      showResults(b);
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (!e.isComposing) pickResult(b, b.sel);
    } else if (e.key === "Escape") {
      e.preventDefault(); e.stopPropagation();
      b.q = ""; b.sel = 0; input.value = "";
      showResults(b);
    } else if (e.altKey && /^Digit[1-9]$/.test(e.code)) {
      e.preventDefault(); e.stopPropagation();
      pickResult(b, +e.code.slice(5) - 1);
    } else if (e.altKey && e.code === "KeyS") {
      e.preventDefault(); e.stopPropagation(); skipItem(b);
    } else if (e.altKey && e.code === "KeyZ") {
      e.preventDefault(); e.stopPropagation(); undo(b);
    } else return;
  });
}

// What the list shows: the matches for the text, or the recent labels when the box is empty.
function showResults(b) {
  const empty = !b.q.trim();
  const rows = empty
    ? b.recent.map((id) => ({ e: b.index.byId.get(id), alias: "" }))
    : search(b.index, b.q, b.recent);
  b.results = rows;
  b.sel = Math.min(b.sel, Math.max(0, rows.length - 1));
  const items = rows.map((r, i) => {
    const li = el("li");
    li.id = `${b.list.id}-${i}`;
    li.setAttribute("role", "option");
    li.setAttribute("aria-selected", String(i === b.sel));
    li.append(el("b", "", i < 9 ? `Alt+${i + 1}` : ""), el("span", "", r.e.name));
    const more = [r.e.path, r.alias && `also called: ${r.alias}`].filter(Boolean).join(" · ");
    if (more) li.append(el("small", "", more));
    li.addEventListener("mousedown", (ev) => ev.preventDefault());  // keep the focus in the box
    li.addEventListener("click", () => { active = b; pickResult(b, i); });
    return li;
  });
  if (!items.length) items.push(el("li", "dl-empty", empty ? "Type to search. Labels you pick appear here." : "No category matches."));
  else if (empty) items.unshift(el("li", "dl-empty", "Recent"));
  b.list.replaceChildren(...items);
  b.input.setAttribute("aria-expanded", String(rows.length > 0));
  if (rows.length) b.input.setAttribute("aria-activedescendant", `${b.list.id}-${b.sel}`);
  else b.input.removeAttribute("aria-activedescendant");
  b.list.querySelector("[aria-selected=true]")?.scrollIntoView({ block: "nearest" });
}

function pickResult(b, index) {
  const r = b.results[index];
  if (!r) return;
  const text = b.q.trim();
  chooseLabel(b, r.e.id, text
    ? { source: "search", query: text, rank: index + 1 }
    : { source: "recent", query: null, rank: null });
}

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
  if (cfg.search) {
    try {
      b.index = buildIndex(window.deskcData(cfg.scheme));
    } catch (error) {
      root.replaceChildren(el("p", "deskc-label-error", `Label: ${error.message}`));
      return;
    }
    b.q = "";
    b.sel = 0;
    b.results = [];
    b.recent = [...b.ans.entries()]
      .filter(([, a]) => a.a === "accept" && a.l && b.index.byId.get(a.l)?.dep === false)
      .sort((x, y) => (x[1].at < y[1].at ? 1 : -1))
      .map(([, a]) => a.l)
      .filter((id, i, all) => all.indexOf(id) === i)
      .slice(0, RECENTS);
    makeSearch(b);
  }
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

// The search box, the results, and the skip and undo buttons of one item.
function searchParts(b, here) {
  const shownLabel = here?.a === "accept" ? b.index.byId.get(here.l) : null;
  const current = el("p", "dl-note", shownLabel
    ? `Current answer: ${[shownLabel.path, shownLabel.name].filter(Boolean).join(" > ")}`
    : here?.a === "skip" ? "Current answer: skipped" : "");
  const actions = el("div", "dl-actions");
  const skip = el("button", "", "Skip (Alt+S)");
  skip.type = "button";
  skip.addEventListener("click", () => { active = b; skipItem(b); });
  const back = el("button", "", "Undo (Alt+Z)");
  back.type = "button";
  back.addEventListener("click", () => { active = b; undo(b); });
  actions.append(skip, back);
  showResults(b);
  return [b.input, b.list, actions, ...(current.textContent ? [current] : [])];
}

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
    if (b.input) {
      main.append(text, ...searchParts(b, here));
    } else {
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
    }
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
    guide.append(el("summary", "", b.input ? "Guidelines" : "Guidelines (G)"), el("div", "", b.cfg.guidelines));
    body.append(guide);
  }
  const keys = !row ? "" : b.input
    ? "Type, then Up and Down and Enter. Alt+1 to Alt+9 pick a result. Esc clears the box."
    : `Keys 1 to ${b.cfg.labels.length} save and move on. S skips. Z undoes.`;
  const note = el("p", `dl-note${b.bad ? " dl-bad" : ""}`);
  note.append(b.note || (alone ? "Open this document on the board to save answers." : keys));
  if (!alone && b.ans.size) {
    const stop = el("button", "dl-stop", "Done for now");
    stop.type = "button";
    stop.addEventListener("click", () => { active = b; pause(b); });
    note.append(stop);
  }
  const lost = document.activeElement === document.body || document.activeElement === root
    || document.activeElement === b.input;  // a redraw takes the focus out of the box
  root.replaceChildren(head, bar, body, note);
  if (b.input && lost) b.input.focus({ preventScroll: true });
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

function send(b, item, answer, label, how = {}) {
  if (alone) return;
  const ms = Math.min(MAX_MS, Math.round(spent(b)));
  parent.postMessage({ deskc: "label", block: b.cfg.id, item, answer, label, ms, ...how }, "*");
}

function choose(b, index) {
  const label = b.cfg.labels[index];
  if (label) chooseLabel(b, label.id, { source: "button", query: null, rank: null });
}

// Save label `id` for the item on the screen. `how` says how the person found it.
function chooseLabel(b, id, how) {
  const row = shown(b);
  if (!row) return;
  const item = rowId(row);
  send(b, item, "accept", id, how);
  if (b.input) {
    b.recent = [id, ...b.recent.filter((x) => x !== id)].slice(0, RECENTS);
    b.q = ""; b.sel = 0; b.input.value = "";
  }
  b.prev = b.prev || new Map();
  b.prev.set(item, b.ans.get(item));
  b.ans.set(item, { a: "accept", l: id, at: new Date().toISOString() });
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
  if (b.input) { b.q = ""; b.sel = 0; b.input.value = ""; }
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
  if (b.input) { b.q = ""; b.sel = 0; b.input.value = ""; }
  b.viewing = item;
  b.note = "";
  b.bad = false;
  render(b);
}

function press(key) {
  const b = active || blocks[0];
  if (!b) return false;
  if (b.input && shown(b)) {  // a key sent from the board goes into the box: it is part of the text
    b.input.focus({ preventScroll: true });
    if (key.length === 1) { b.input.value += key; b.q = b.input.value; b.sel = 0; showResults(b); }
    return true;
  }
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
  (blocks[0].input || blocks[0].root).focus({ preventScroll: true });
  active = blocks[0];
  addEventListener("load", () => parent.postMessage({ deskc: "labeling" }, "*"));
}
})();
