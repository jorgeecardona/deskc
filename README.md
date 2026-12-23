<h1 align="center">deskc</h1>

<p align="center"><strong>Open a local board, ask your agent for design options, then read them and choose.</strong></p>

<p align="center">
  <a href="https://pypi.org/project/deskc/"><img alt="PyPI" src="https://img.shields.io/pypi/v/deskc?style=flat-square"></a>
  <a href="https://pypi.org/project/deskc/"><img alt="Python versions" src="https://img.shields.io/pypi/pyversions/deskc?style=flat-square"></a>
  <a href="https://cardona-oss.gitlab.io/deskc/"><img alt="Docs" src="https://img.shields.io/badge/docs-cardona--oss.gitlab.io%2Fdeskc-blue?style=flat-square"></a>
  <a href="https://gitlab.com/cardona-oss/deskc/-/pipelines"><img alt="Pipeline" src="https://img.shields.io/gitlab/pipeline-status/cardona-oss%2Fdeskc?branch=main&style=flat-square"></a>
  <a href="https://gitlab.com/cardona-oss/deskc/-/blob/main/LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue?style=flat-square"></a>
</p>

<p align="center">
  <a href="https://cardona-oss.gitlab.io/deskc/">Docs</a> ·
  <a href="https://gitlab.com/cardona-oss/deskc/-/blob/main/CHANGELOG.md">Changelog</a>
</p>

---

## Overview

deskc shows design options and documents in your browser. The files are the source of truth: an
agent writes them (through an MCP server or by editing files), and every open page updates at once.
You read a document or compare options in the reading pane, leave notes, and pick an option. Your
pick is saved in the file.

The list on the left is the library: documents (grouped), designs and screenshots. A press opens
one in the pane. A visit with no address opens the document the agent changed last, else the one
you read last. **Close** closes the pane: then pick the next thing in the list.

The search box above the list looks in the text of every document. Press `/` to reach it. A result
shows the words in context, and a press opens the document at the first hit. When the words are
under a heading, the result shows that heading and a press opens the document there.

A typo still finds the word (`lisbn` finds Lisbon, `harbor` finds harbour). With 2 or more words,
a document that misses one of them comes after the ones that have all. A word in the title counts
most, then a heading, then the text.

The browser's Back button walks the pages you opened. A dot marks a document with new parts. In a
narrow window the list is a drawer: press **Contents**.

The buttons over the list show one kind: Notes, Notebooks, PDF, Tables, Slides, or the documents
that changed. A group or space heading closes and opens its documents on a press. The heading of
the document shown stays open, and a search looks in closed headings too. With the keyboard: up and
down move along the list, left and right close and open a heading, `Esc` shows all again. The
browser remembers the button and the closed headings.

Drag the right edge of the list to make it wider or narrower. Double-click the edge for the default
width. With the keyboard: Tab to the edge, then the arrow keys. The browser remembers the width.

Use it to compare alternative pages or visual designs side by side while an agent works.

Status: alpha. Design options, documents, slides and screenshots work. Sheets are not built.

## Install

```bash
uv tool install deskc
```

Python 3.12 or later. Linux, macOS, Windows (not tested on the last two).

## Quickstart

1. From a clone of this repo, copy the sample into a folder:

   ```bash
   cp -r examples/product ./product
   ```

2. Add the MCP server to Claude Code. Run this once, from any folder:

   ```bash
   uvx deskc install
   ```

   deskc then works in all your projects, and Claude Code does not ask before it starts it. A
   project gets a board only when it has something to show.

   To share the setup with a team through git, run `uvx deskc install --project` in the project
   folder instead. It writes `.mcp.json`, and Claude Code asks each person before it uses it.
3. Start the agent. `deskc mcp` starts the hub, a background process, and adds your project to it.
4. Run `deskc open`. It prints the address of the board and opens it in your browser.
5. Press a design in the list to see its options. Click **Choose** on the one you want.
6. Ask the agent for a new option. It calls `propose_option` and the option appears as a new tab.

## Addresses

There is one hub per user, on port 8765. Every project has its own address on it.

```text
http://localhost:8765/            the list of all projects
http://cabildo.localhost:8765/    the project "cabildo"
http://cabildo.localhost:8765/#doc/plan    one document
http://cabildo.localhost:8765/#home        one design, its options in tabs
http://cabildo.localhost:8765/#home/b      the same design with option b selected
http://cabildo.localhost:8765/#board       the board with nothing open
```

- The name is the folder name. If two folders have the same name, the second is `parent-name`.
  A name never changes once given.
- The project root is the nearest folder above where you run deskc that has `product/`, else
  the nearest with `.git`. Use `--root DIR` to set it.
- Chrome, Firefox and Edge open `*.localhost` by themselves. Safari is not tested.
- The Lean syntax colours need Safari 16.4 or newer (the grammar uses regex lookbehind). Other browsers are current.
- Port 8765 is used by another program? Set `DESKC_PORT=8800` for deskc and the agent.

## The hub

The hub is not part of an agent, so it keeps running when the agent exits. Several agents, in any
project, share it.

- The tools check the hub before each call and start it again if it stopped or is older than the
  installed deskc.
- `deskc start` starts the hub and prints its address. It opens no browser and needs no project,
  so it works from any folder. If a hub already runs, it prints its address and version.
- `deskc open` prints the board address and the log file. `deskc stop` stops the hub, so every
  board.
- `deskc restart` stops the hub and starts it again with the installed deskc. After an upgrade you
  do not need it: a hub that deskc started finds the newer deskc within 20 seconds and restarts
  itself. Open pages reload themselves. It prints the old and new version, the address, each
  project with its documents, designs and folder, a mistake in a `deskc.toml`, the projects left
  out because they were empty, the log file and the settings file.
- `deskc forget [name]` removes a project from the list. Its files stay.
- A project gets a board on its first write (`propose_option`, `write_document` and the other
  tools that change the board), or at once if it already has a design or a document. An agent that
  only reads never adds a project. When the hub starts, it drops projects with no design and no
  document.
- Every write result has a link the agent can give you: `All options: <address>#<design>` for a
  proposal, else `Board: <address>`.
- When an agent proposes an option or writes a document and no page of that project is open, the
  hub opens the new page in your browser. It does this at most once every
  10 minutes per project. It does nothing over SSH or without a display. Set `DESKC_NO_OPEN=1` in
  your shell profile to turn it off, then run `deskc stop` so the next hub picks it up.
- `?embed=1` hides the header and the contents list, for a program that shows the board inside its
  own page. `?focus=<design>/<option>` opens one option. `?focus=doc/<slug>` opens a document.
- State and the log are in `~/.local/state/deskc/`.
- `deskc serve` runs the hub in the terminal instead. `deskc mcp --no-board` serves only the
  tools.
- The hub answers only requests for `localhost`, `127.0.0.1` and `*.localhost`. It refuses a
  change that comes from another web page.

If the hub is down, the agent's work is not lost: the tools write the files, and the board shows
them when the hub starts.

## Files

```text
product/designs/<design>.yaml     view, title, chosen, options (id, file, note, state, x, y, width)
product/designs/<design>/<id>.html   one full HTML page per option
product/designs/<design>/shared.css  optional stylesheet shared by the options of a design
product/notes.jsonl               notes (with pins), choices, the agent's answers: one per line
product/docs/<document>.md, .html  a page to read: markdown or HTML
product/shots/<id>.png, <id>.yaml screenshots you pasted (ignored by git)
```

`--root DIR` sets the folder that holds `product/` (default: the current folder).

## Compare options

- Give every option of a design the same `width`. The pane shows the real layout, scaled down
  when the window is narrower. Without `width` the page is as wide as the pane.
- Press a design in the list, or open its `#<design>` link, to see its options in the pane: a row
  of tabs with each name and note, and the selected option large below. Flip with the tabs, the
  left and right arrow keys, or the keys 1 to 9. Click **Choose** there to choose.
  **Esc** drops a pin.

## Feedback

People talk to the agent through the board. Everything is one file, `product/notes.jsonl`, that
only grows: one JSON event per line.

- Open an option, type in the box, then **Add note** or **Changes wanted** (needs text).
- **Select words** in a document or HTML option, then write: the note is on those words. The agent
  gets them, and they stay highlighted until it handles the note. If a rewrite removes the words,
  the agent is told.
- **Pin** (or `P`), then click a spot, makes the note point at it. `Esc` drops the pin.
  - HTML option: the agent gets the element's text and CSS selector. A numbered marker stays on the
    element until the agent handles the note. It is hidden when the element or its text changes.
  - Story or app page: the agent gets the position in the visible frame, which is wrong if the page
    was scrolled. The marker shows when you hover the note.
- **Choose** adds a choice event.
- The agent reads the events that it has not handled with `get_feedback`, or waits for them with
  `wait_for_feedback` (up to 300 s). It answers with `reply_feedback`, which shows its reply under
  your note and marks the event handled.
- Each tool result ends with "N unhandled feedback event(s)" while something waits, so the agent
  sees feedback without polling.
- A document with notes shows a line in the list. It says "changes wanted" until the agent handles the event.

## Documents

A document is a page to read, with nothing to choose: a report, an explanation, charts. Ask the
agent for a document. It opens as one page, and its link can be bookmarked.

- Text documents are markdown, GitHub style: tables, task lists, footnotes, `> [!NOTE]` boxes.
- A `mermaid` code block draws a diagram. Mermaid ships with deskc, so it works offline.
- A code block with a language (```python) is coloured and has a **Copy** button in the full-size
  view. highlight.js ships with deskc, so it works offline. ```lean (or ```lean4) is coloured too.
  In HTML use
  `<pre><code class="language-python">`.
- **Zoom** on a diagram shows it over the whole page: the wheel zooms, a drag moves, Esc closes.
- Documents with their own charts or layout are HTML. `<pre class="mermaid">` works there too.
- Pictures: the agent copies them in with `add_image`, to `product/docs/assets/`.
- Click a picture to see it over the whole page: the wheel zooms, a drag moves, Esc closes.
- Documents have a reading page like an article: Inter for the text, a serif (Source Serif 4) for
  headings, a comfortable line length, and tables centred with a rule above and below.
  The fonts ship with deskc. In markdown, `---:` under a table heading right-aligns a number column.
- A paragraph `Table: words` right above a table is its caption, and `Figure: words` right below a
  picture or a diagram is its caption. The page numbers them (Table 1, Figure 1).
- The **Aa** button in a document sets the style (Sans, Serif, Editorial) and the text size (S, M, L).
  The **Width** button next to it sets the page width: Document (the width the author set),
  Narrow, Normal, Wide or Full. Both choices are kept in the browser, for each board. Print uses the
  style and ignores the size and the width.
- The agent sets the default margins with `width` (`narrow`, `normal`, `wide` or `full`) in
  `write_document`, or `width: wide` in the file's settings. The reader's choice wins.
- The list has the newest document first. Press one to read it. Notes and pins work on it. With
  four or more documents there is a box to find one by name.
- Documents of one piece of work can share a group (`write_document` with `group`). The
  **Contents** list shows them together under the group name, in name order. A group of one
  document is listed like the others.
- Link: `http://<project>.localhost:8765/#doc/<name>`.
- After the agent rewrites a document, new and changed parts are marked until you close it.
- The agent can change one part (`patch_document`) without sending the whole document. If the
  text is in more than one place, the error lists the line of each match. `section` (a heading, or
  a slide number) limits the change to that part. A wrong heading lists the headings.
- For a table that changes a lot, use a `table` block with `add_data` and `key:`, not a markdown
  table: `patch_document` finds a row by its text.
- With the board open, the agent is told about a broken diagram, a script error or a slide that is
  too long, right after it writes. The same for HTML design options.
- A long document lists its headings beside the text when the window is wide enough.
- Your browser remembers where you were: the view of the board, how far you read a document, and
  the slide you were on.
- Link one document to another with `[words](other-name.md)`. **Back** returns. An outside address
  is shown at the bottom, and you choose to open it. The agent is told about a link to a document
  or a heading that is not there.
- **Full screen** (or `F`) shows the document full screen, to show it to other people. `Esc`, or the **Board** button in the top right corner, comes back. A document with slides keeps its arrow keys. The button is hidden in a browser that cannot show full screen.
- **Save PDF** makes a PDF file of it on A4 (Letter in a US browser) with page numbers, and downloads it. It needs Chrome, Chromium or Edge on this computer. **Print** opens the print dialog of your browser instead. **Remove** moves its file to `product/docs/.trash/`.

### Document history

Use this to see what a document said before, compare two versions, or bring one back. Open a
document and press **History**.

deskc keeps a version of every markdown and HTML document each time it changes: a
`write_document`, a `patch_document`, a restore, or a change to the file made outside deskc
(for a file of a space too). Edits by one author less than 10 minutes apart are one version, so
ten patches make one row. The author is the agent's client name, `person`, or `file`.

- The panel lists versions, newest first, grouped by day. Click one to read it. **Show changes**
  marks added lines in green and removed lines in red, against the version before or against the
  document now.
- **Name this version** gives it a name, such as "Before the review". A named version is never
  deleted.
- **Restore this version** makes it the document. It is saved as a new version, so nothing is
  lost. A file of a space cannot be restored: deskc does not change it.
- Notebooks, PDF files and tables have no history.

The agent has `list_versions`, `read_document` with `version`, `name_version` and
`restore_version`.

Versions are in deskc's state folder (`DESKC_STATE`, else `~/.local/state/deskc/history`), not in
the repository, so a commit never publishes a draft. Retention: every version of the last 30
days is kept. Older unnamed versions are folded to the last one of each day. A document keeps at
most 300 unnamed versions. Named versions stay.

### Math

Write math as LaTeX: `$x^2$` or `\(x^2\)` in a line, and `$$` or `\[` `\]` on their own lines for a
block. A `\begin{align}` environment on its own lines is a block too. `$$x$$` inside a line stays
in the line and uses the big forms (sums with limits above and below). Code is never read as
math. KaTeX ships with deskc, so it works offline. No space just inside the `$`. `$5 and $10` stays text.
Write `\$` for a dollar sign next to a formula. In a table cell write `\lvert` for `|`. In HTML
use `<span class="math inline">` or `<div class="math block">`. A formula that does not parse
is shown in red, and the agent is told.

### Save a document as a PDF file

Run this in the project folder. The document is a slug (the name in its address) or the path of its file:

```bash
deskc export brief
deskc export docs/adr/0003-cache.md -o decisions.pdf --paper letter --style serif
```

- It writes `<slug>.pdf` in the current folder, or the file or folder you give with `-o`.
- It works for markdown, HTML, notebooks, spreadsheets and slides (a slide is a page).
- The hub runs your Chrome, Chromium or Edge without a window, on the page that the Print button
  prints. Nothing leaves your computer.
- To use another browser, set `DESKC_BROWSER` to its command, then run `deskc restart`.
- A document that is a PDF already is refused.

### React

A `react` block shows a live component. Export it as the default, and size it with `width`:

````markdown
```react
import { useState } from "react";

export default function Counter({ width }) {
  const [n, setN] = useState(0);
  return <button style={{ width }} onClick={() => setN(n + 1)}>Pressed {n} times</button>;
}
```
````

- Imports: `react`, `react-dom`, these `@visx` packages: `axis`, `curve`, `event`, `gradient`,
  `grid`, `group`, `heatmap`, `hierarchy`, `legend`, `scale`, `shape`, `text`, `tooltip`,
  `xychart`, and `d3-array`, `d3-format`, `d3-time-format`. Nothing else, and nothing is fetched.
- JSX and TypeScript both work. Each block is on its own.
- In an HTML document or a design option, write `<script type="text/react">` instead.
- A block that fails shows its error, and the agent is told.

#### Data files

A large table does not belong in the block. The agent copies a JSON, JSONL or CSV file in for the
document (`add_data`), and every block of that document reads it by name:

```react
import { data } from "deskc";

export default function Total() {
  const rows = data("sales.csv"); // a list of rows, keyed by the header row
  return <p style={{ height: 24 }}>{rows.reduce((sum, row) => sum + row.units, 0)} units</p>;
}
```

- In an HTML script, call `deskcData("sales.csv")`.
- JSONL is one JSON object per line, read as a list of rows. A bad line is refused with its line number.
- CSV needs a header row. A cell that is a number is a number. `007`, dates and `true` stay text.
- The files are in `product/docs/data/<document>/`. At most 2 MB for one document. A link in
  that folder is ignored.
- Documents only, not design options. Removing a document moves its data to the trash with it.

### Tables

A `table` block draws a data file as a table. Sort by a click on a column. Type in the box to
filter. Totals follow the rows that are left.

````markdown
```table
data: orders.csv
key: id
columns:
  units: {total: sum}
  price: {prefix: "$", decimals: 2, total: avg}
```
````

- `data` is a file added with `add_data`. CSV, or JSON as a list of objects.
- `key` is a column with a different value in every row. Optional.
- Per column: `label`, `prefix`, `suffix`, `decimals`, `thousands` (`false` for a year or an id),
  and `total` (`sum`, `avg`, `min`, `max` or `count`). Put a column name that is a number, `yes`
  or `no` in quotes.
- The board draws the rows, so you can comment on them and they print. At most 2,000 rows.
- A comment on a row can lose its words after a sort. The agent is told when that happens.
- In an HTML document, write `<pre class="table">` with the same lines.

### Charts

A `chart` block draws a data file as a line, bar, area or scatter chart. Hover shows the values.
Click a name in the legend to hide or show a series. Arrow keys move along the chart.

````markdown
```chart
type: line
data: sales.csv
x: month
y: [north, south]
title: Units sold per month
y_label: Units
```
````

- `data` is a file added with `add_data` (CSV, or JSON as a list of objects). Or write `rows:`
  with a short list, such as `rows: [{m: Jan, v: 3}, {m: Feb, v: 5}]`.
- `type` is `line` (the default), `bar`, `area` or `scatter`.
- `x` is one column. `y` is one column or a list of columns, one series each.
- `color` is a column that splits one `y` column into series. Use it for a scatter chart.
- `title`, `x_label`, `y_label`, `height` (pixels, 120 to 1200, default 320) are optional.
- `format` is a d3 number format for the values, such as `,.0f`, `$,.2f` or `.0%`.
- A wrong option, column or file is returned by `write_document` with the valid ones.
- The chart is drawn with the visx files that a `react` block loads, so it adds no library. It
  follows the width of the document, has light and dark colours, and prints as it is. A table of
  the data is under "Data".
- At most 5,000 rows. In an HTML document, write `<pre class="chart">` with the same lines.

### Questions

An `ask` block puts a question in a document. The person picks and presses Send. The agent reads the
answer with `get_feedback`, as an event of kind `answer`.

````markdown
```ask
question: Which database do we use?
options: [Postgres, SQLite, Other]
```
````

- `options` is 2 to 12 short texts. Put `yes`, `no` and numbers in quotes.
- `type: multi` lets the person pick any number. The default is `choice`: exactly one.
- `id` names the question. The default is a hash of the question, so give an `id` if you may
  reword it, or ask the same words twice.
- The event has `ask` (the question), `ask_id` and `choices` (a list). Only the newest answer to
  a question is listed as unhandled.
- A person pastes free words as a note, not in an `ask`.
- The form shows the last answer after a reload. At most 10 questions in a document.
- In an HTML document, write `<pre class="ask">` with the same lines.

### Label data

A `label` block lets a person label the rows of a data file, one at a time, with the number keys.
The agent adds the data and the scheme with `add_data`, then writes the block.

````markdown
```label
data: tweets.jsonl
scheme: tweets-scheme.json
labels: tweets-labels.jsonl
```
````

`tweets.jsonl`: one JSON object per line. Every row needs a unique `id` (text or a whole number).

```text
{"id": "t1", "text": "The new board is great"}
{"id": "t2", "text": "It crashed twice today"}
```

`tweets-scheme.json`: the labels, the guidelines, and a version.

```json
{
  "version": 1,
  "task": "sentiment",
  "labels": [
    {"id": "pos", "name": "Positive"},
    {"id": "neg", "name": "Negative"},
    {"id": "neu", "name": "Neutral"}
  ],
  "guidelines": "Label the feeling of the writer, not the topic.",
  "merge": {}
}
```

- A person sees one item, the labels as buttons, and the guidelines beside the item.
- Key `1` to `9` saves that label at once and shows the next item. There is no Enter. `Z` undoes
  the last answer. `S` skips the item: a skip is its own answer (`skip`, no label), not a label.
  `G` shows or hides the guidelines.
- The block starts at the first item with no answer, so closing the page and coming back resumes.
  The header shows done, skipped and left, with a progress bar.
- You get one event per sitting, not one per item. It has kind `labeling` and arrives when the
  person presses "Done for now", goes quiet for 2 minutes, or answers the last item. Its text
  has the counts. Read the labels from the answers file.
- `data` is a `.jsonl` file and `scheme` a `.json` file, both copied in with `add_data`. A scheme
  has 1 or more labels. A label has a stable `id` (lower case letters, digits, `-`, `_`) and a
  `name` for people. Change `name` freely. Never change an `id`.
- With 9 labels or fewer the page shows buttons. With 10 or more the page shows a search box
  instead, so a taxonomy of thousands works. The count leaves out `deprecated` labels.
- A label can also have `aliases` (a list of other words for it), `parent` (the `id` of the label
  above it: it must exist, and parents must not loop), `description` and `deprecated` (`true`: the
  label is not offered and the hub refuses it, but old answers keep it).

```json
{"id": "water-bottles", "name": "Water bottles", "parent": "drinkware",
 "aliases": ["flask", "canteen"]}
```

- Search box: type, then Up, Down and Enter to pick. Alt+1 to Alt+9 pick the first nine results.
  A digit is part of the text. Esc clears the box. Alt+S skips and Alt+Z undoes. Each result
  shows its path (`Kitchen > Drinkware`) and the alias that matched. With an empty box the last
  8 labels you picked are listed. Results are ordered: the name is the text, the name starts with
  it, each word starts a word of the name, an alias, a word of a parent, then a small typo. The
  search runs in the page: 10,000 labels answer in under 50 ms.
- The page reads the scheme from the data file once per page load. It sends only the item id and
  the label id to the hub.
- `labels` names the answers file. The default is the data name plus `-labels.jsonl`. The file is
  `product/docs/labels/<document>/<name>`. It is the export: copy it.
- `show` is the row field to draw (default `text`). `title` is optional.
- `merge` maps an old label `id` to a new one, such as `{"bad": "neg"}`. It is applied when the
  file is read. The file is never rewritten. Raise `version` when the labels change.
- The answers file is append-only JSONL. Each line has `id`, `input_hash`, `task`, `answer`
  (`accept`), `label`, `by`, `at`, `ms`, `scheme` (the version), `query`, `rank`, `source` and
  `prefill`. `source` is `button`, `search` or `recent`. `query` is the text typed in the search box
  and `rank` is the 1-based place of the label in the results for it: both are `null` for a button
  or for a recent label picked with an empty box. `ms` is the time the item was visible.
  The last line of an id is its answer. Undo adds a line that restores the answer before
  (`"undo": true`). An `undo` answer means no answer is left.
- The hub is the only writer, under one lock. The page sends only the item id and the label id.
  The hub reads the document, the data and the scheme again, and writes nothing for an id or a
  label that is not there. Do not edit the file while the hub runs.
- A half-written last line (a crash) is ignored when reading and cut off at the next write.
- In an HTML document, write `<pre class="label">` with the same lines.

### Slides

Ask the agent for slides. They are a document that shows one slide at a time.

- Move with the arrow keys or the numbers under the slide. Green numbers have changes.
- A note or pin is saved with its slide number.
- **Print / PDF** gives one page per slide.

The file is markdown with `slides: true` at the top. A line with only `---` starts a slide:

```markdown
---
slides: true
---
# First slide

---

## Second slide
```

## Screenshots

To show the agent something you see, take a screenshot and paste it on the board (Ctrl+V), or drop
an image file. It opens full size: **Pin** a spot and write what is wrong.

- The agent gets an `image` event with the file path, then your notes and pins.
- PNG, JPEG or WebP, up to 10 MB.
- Files are in `product/shots/`. That folder has a `.gitignore`, because a screenshot can show
  private data. Delete the `.gitignore` to commit them.
- **Remove** deletes the file.

## Files of the repository

Folders of documents in the repository show on the board with no setup. Nothing is copied.

deskc finds a folder by itself when it holds at least 2 documents (`.md`, `.ipynb`, `.pdf`,
`.csv`, `.tsv`, `.xlsx`, `.jsonl`, `.ndjson`). It is listed as a space named by its path with
dashes: `docs/adr` is `docs-adr`. The heading says **found**.

- In a git repository the files are the ones `git ls-files` lists, so `.gitignore` is respected.
  Elsewhere deskc walks the folders and skips `node_modules`, `.venv`, `venv`, `.git`, `dist`,
  `build`, `site-packages`, `__pycache__`, `target`, `vendor`, dot folders and symlinks. The walk
  goes 6 folders deep and stops after 20,000 files.
- `product/` and the repository root are not found. A found folder with several kinds of file
  shows all of them.
- At most 20 spaces in all: the ones of `deskc.toml` first, then the found ones with most files.
  A space shows at most 500 files.
- The search is kept for 30 seconds. **Settings**, **Folders**, **Rescan** looks again now.

To pin a found folder, or to add any other, open **Settings**. Under **Folders**, press **Pin**
next to a found one, or type a path (`docs/adr`) and press **Add folder**. deskc checks that the
folder exists, is inside the repository and holds documents. It then adds a `[[space]]` block at
the end of `deskc.toml`, and creates the file if it is missing. The rest of the file, comments
included, stays as it is. A `deskc.toml` that is not valid TOML is refused and not changed.
Pinning keeps the name, so the document ids stay the same.

An agent calls `add_space(path, name=None, include=None)` to do the same. Example:

```text
add_space(path="docs/adr")
added space docs-adr: docs/adr (*.md) to deskc.toml. Its files are read-only. Give the person the board link.
```

You can also write the file yourself. `deskc.toml` at the root of the repository:

```toml
[[space]]
name = "decisions"    # the heading in the list
path = "docs/adr"     # a folder of the repository
include = "*.md"      # *.md, *.ipynb, *.pdf, *.csv, *.tsv, *.xlsx, *.jsonl or *.ndjson. "**/*.md" also reads the folders below. A list such as ["*.md", "*.csv"] reads several kinds
order = "name"        # "name" or "updated"

[discover]
enabled = true            # false turns the search for folders off
ignore = ["docs/trees"]   # folders (and the ones below) that the search leaves out
```

A `[[space]]` always wins over a found folder: the same path, or the same name, is not found
again. With no `deskc.toml` at all, folders are still found.

- Markdown, Jupyter notebooks (`*.ipynb`), PDF files, and tables (`*.csv`, `*.tsv`, `*.xlsx`, `*.jsonl`, `*.ndjson`) are read. They are shown, and a person can
  comment on them. Markdown and notebooks are searched too.
- A notebook looks like JupyterLab, read only. Each cell is a card. In a code cell the code has an
  `In [n]:` prompt on a grey band, and below it a line, then the result with an `Out [n]:` prompt.
  An error has a pale red box and `stderr` text a pale orange one. A text cell shows its rendered
  markdown, and its **Markdown** button shows the source. Nothing runs. An HTML output (a pandas
  table) is shown in a frame that fits its content and runs no script of the notebook.
- The look of notebooks is a setting. Open **Settings**, then **Notebook look**. Pick one of three
  themes: Warm (the default), Dark code (dark code cells) or Paper (no boxes, serif text). You can
  also change the accent colour, the code font (monospace only), the text font and the text size.
  **Reset** goes back to the default. The choice is kept in this browser and used by all
  notebooks. An open notebook changes at once. Print and Save PDF keep the theme but print code
  cells light, so a dark theme prints readable. A table output keeps its own light style.
- A PDF is drawn with pdf.js, which ships with deskc. The words can be selected, so a person can
  comment on them. The search finds words inside the text of a PDF, and a result shows the page
  ("p. 12"). The hub reads each PDF once in the background, one at a time, with `pypdf` (installed
  with deskc), and keeps the text in `pdf-text/` of the state folder (`DESKC_STATE`). Limits: a file
  up to 50 MB, 3,000 pages, 60 seconds. A file that hits a page or time limit is searched in part.
  A scanned PDF (pictures only, no OCR), a PDF with a password and a broken file are not searched
  by text, and the list says so. While PDFs are being read, a search says how many are left.
- A CSV or TSV file is shown as a spreadsheet: column letters, row numbers, a formula bar that shows
  the whole text of the cell you click, sorting on the first row, and a filter box. Cells show as written. The
  separator (`,` `;` tab or `|`) and the encoding (UTF-8, UTF-16, Windows) are found from the file.
  The page draws the first 2,000 rows (fewer for a wide file) and says how many there are. Sort,
  filter and search use the drawn rows only. A file up to 5 MB is read. The agent reads its text.
- A JSON Lines file (`*.jsonl` or `*.ndjson`) is shown the same way, one row for each line. The columns are the
  keys of all the lines, in the order first seen. A list or an object in a cell is compact JSON, a
  missing key is an empty cell and a `null` shows as *null*. A line that is not a JSON object is
  left out, and the page says how many and the first line number. The limits are those of CSV.
- An Excel workbook (`*.xlsx`) looks the same, with the sheets as tabs at the bottom, hidden sheets
  too (in italics). Print gives every sheet. Dates, percents and decimals show as Excel shows them. A formula shows the value
  Excel saved: deskc never calculates, so a file written by a script that did not calculate has
  empty cells there. Nothing runs. The file is read with no extra package, and a file that
  unpacks to a very large size, or has a DOCTYPE, is refused. The first sheet row is the header.
  Pictures, charts and merged cells are not shown. Old `.xls` files and files with a password
  are not read.
- The agent cannot change them: a write, patch or remove answers "read-only".
- The list on the left has one heading for each space. Its documents are marked read-only.
- A mistake in the file (a path outside the repository, an unknown setting) refuses the whole
  file, and the list shows the message. No folder is found while the file is wrong.
- Paths are relative. A symlink, a dot folder, a file over its limit (2 MB for markdown, 5 MB for a notebook or table, 50 MB for a PDF) and anything past 500 files in a
  space is left out.
- The file holds no command. `on_event` stays in `~/.config/deskc/config.yaml`. It cannot set
  `anthropic_api_key_file` either: that goes in `~/.config/deskc/config.toml`.
- Images with a relative path in these documents are not shown yet.

### Leave a space out of Recent

"Recent" at the top of the list shows the 5 documents that changed last. A space with many generated
files can fill it. To keep its files out, add `recent`:

```toml
[[space]]
name = "proofs"
path = "proofs"
recent = false
```

The files are still listed under the name of the space, and search finds them.

### Declaration cards

For a space that lists declarations (theorems, definitions), add `look`:

```toml
[[space]]
name = "proofs"
path = "proofs"
look = "declarations"
```

Each markdown file then reads as a column of cards. Other spaces do not change. Any other value of
`look` is an error.

A program that writes these files uses plain markdown, in this order:

```text
# Pkg.Module

## Pkg.Module.name

Optional doc comment, any markdown.

kind: theorem, Pkg/Module.lean:42

Explanation (agent-written, not checked): What the statement says.

(a code block: the statement)

(a second code block: the proof)

Uses: [a](other.md#pkgothera), [b](other.md#pkgotherb)

Used by: nothing in this project
```

- A heading (level 2 or lower) with a `kind: X, path:line` paragraph before the next heading is a
  card. `X` is a word such as `theorem`, `lemma`, `def`, `structure` or `instance`.
- Cards are numbered by kind in reading order: "Theorem 3.", "Definition 1.".
- The first code block after the `kind:` line is the statement. Later code blocks start closed.
- An explanation longer than 170 characters shows 2 lines and opens on a click.
- `Uses:` and `Used by:` lines hold only links separated by commas, or `nothing in this project`.
  They are drawn as chips. More than 9 show 8 and "+N more".
- Names are shortened in the headings and the contents list: the `# ` title, its endings and its
  first part (`Pkg.Module.`, `Module.`, `Pkg.`), and a prefix that more than half of the names
  share. Links to a heading still use the full name.
- Put the main results first yourself: deskc keeps the order of the file.
- The text is in a serif font unless the reader picks **Editorial**.
- Search opens a closed part that holds a match. Print and PDF show everything open.

## Needs of prodc

Use this when the repository keeps its product needs with [prodc](https://pypi.org/project/prodc/).
deskc shows them as read-only pages in a space named `prodc`. There is nothing to set up.

The space appears when the project folder, or a folder above it up to the one with `.git`, has a
`prodc.toml` or a `product/needs` folder. The files are the ones `prodc.toml` lists under `[prodc]`
(`needs`, alias `files`, and `issues`). Without `prodc.toml` deskc reads `product/needs/*.yaml` and
`docs/issues/*.md`.

The first page is `prodc-board`, "Needs board": one row per need (need, text, who, state, proofs,
open issues, last source date), in a group per release with "12 of 20 delivered" on top and a total
at the top of the page. `prodc-by-state`, "Needs by state", has the same rows with the needs that
are not delivered first. They are markdown tables, not `table` blocks, because a `table` block cannot
hold a link to the page of a need. The board's search finds a row by its words.

`prodc-issues`, "Issue board", is a table per status (open first, done last) from the front matter
of the issue files: title, needs as links, owner and filed date. `prodc-plan`, "Plan", lists the
releases in the order of the files with shipped, number of needs and delivered, and marks the current
one when `prodc plan --json` names it. A file may write `releases:` or `milestones:` (prodc 0.11.22);
with `milestones:` the column and the plan say "Milestone". `shipped:` may be `true` or a date.

`prodc-status`, "Status", has the count of needs by state with a share, then the needs that are not
delivered (BROKEN, HOLE, PENDING, UNRESOLVED) and then the delivered ones, each a link, and the
delivered count of each release.

Each need is a page named `prodc-need-<id>`, for example `prodc-need-dk-27`. It shows the text, each
source (who, date, quote, locator), the proofs, the releases that list it and the issues that name it
in `needs:`. A file that does not parse is listed on the page `prodc-problems`.

Each release in the files is a page named `prodc-release-<id>` (`prodc-release-0-2` for release
`0.2`). It lists the needs of the release, each one a link, with its state, whether `plan.yaml`
says it shipped, and the delivered and total counts from prodc.

The pages are kept in the hub's state folder, not in the repository. They are made again when a prodc
file changes.

deskc shows only what the files hold. It never decides whether a need is delivered. If `prodc` is on
the `PATH`, deskc runs `prodc status --json` (read-only, 10 second limit, once per change of the
files) and shows the state as prodc gives it. `prodc` runs in one background thread, so a page
never waits for it: it says `state loading` until the answer arrives. Without `prodc`, or if it fails, a page says
`state unavailable (prodc not found)` and still shows the file data.

## Lint rules

Add a `[lint]` table to `deskc.toml` to make deskc check each markdown document against named
rules. Nothing is checked until you add the table.

```toml
[lint]
no-todo = "error"
heading-levels = "warn"
no-em-dash = "off"
```

Each rule is `"error"`, `"warn"` or `"off"`. A rule that is not in the table does not run. An
unknown rule name is reported with the list of rules.

| Rule | It reports |
| --- | --- |
| `no-todo` | TODO, FIXME or XXX as a whole word in prose |
| `heading-levels` | no `#` title line, a second `#` line, or a heading that skips a level (`#` then `###`) |
| `no-em-dash` | the character U+2014 in prose |

- Fenced code blocks and inline code are not checked.
- `write_document` and `patch_document` end their result with one line for each problem:
  `Lint no-todo, line 12: "TODO fix this". Do the work or remove the word.` A warning says
  `(warn)` after the rule name.
- The document is always written. When a rule is `"error"`, the result also says the document
  has errors to fix, so the agent writes it again.
- `lint_file(path)` returns the same lines for a markdown file of a space that the agent edited on
  disk. The path starts at the repository root.
- HTML documents are not checked. The board shows nothing new.

## Tell another tool

The agent sees your note on its next tool call, or while it waits in `wait_for_feedback`. To reach
an agent that is idle, give the hub a command to run on each choice and note.

Write `~/.config/deskc/config.yaml`:

```yaml
on_event: [/home/me/bin/tell-my-agent]
```

The command gets one event as JSON on stdin:

```json
{"project": "shop", "root": "/home/me/shop", "id": "6846d60a", "at": "2026-12-07T06:30:09+00:00",
 "target": "home/a", "author": "person", "kind": "changes", "text": "use blue", "ref": null}
```

- It is an argument list, run without a shell.
- Events run one at a time, in order. A command that takes more than 10 seconds is killed.
- Failures go to the hub's log. There is no retry.
- Only this file sets it. `product/deskc.yaml` cannot, so a cloned repository runs nothing.

## Set the Anthropic key file

One global setting says where your Anthropic API key is. The setting is a path, never the key.
deskc does not read the key. It checks the file and gives the path to the tool that needs it.

1. Type the key without saving it in shell history, then write the file:

    ```bash
    read -rs KEY && printf '%s\n' "$KEY" > ~/.config/deskc/anthropic.key; unset KEY
    ```

2. Make the file private. deskc refuses a file that group or others can read:

    ```bash
    chmod 600 ~/.config/deskc/anthropic.key
    ```

3. Add one line to `~/.config/deskc/config.toml`:

    ```toml
    anthropic_api_key_file = "~/.config/deskc/anthropic.key"
    ```

4. Check it. `deskc config check` says what is set. `deskc config get anthropic_api_key_path`
   prints the path only. Neither prints the key.

- A repository's `deskc.toml` cannot set it. Only this file (or `config.yaml`) can.
- The same key in `config.toml` and `config.yaml` is an error that names both files.
- The key is never in a log line, a hub `/api/*` answer or an error message.
- To give a tool the key as `ANTHROPIC_API_KEY` instead, see "Where deskc keeps keys and tokens".

## Where deskc keeps keys and tokens

Keys and tokens go in one file, `~/.config/deskc/env.toml`, with one `NAME = "value"` per line.
deskc never prints a value. `deskc env run` gives them to a tool you start.

1. Type the key without saving it in shell history:

    ```bash
    read -rs KEY
    ```

2. Create the file with mode 600 (deskc refuses a file that group or others can read):

    ```bash
    install -m 600 /dev/null ~/.config/deskc/env.toml
    ```

3. Add the line. `sed` escapes backslashes and double quotes in the key. Then forget the key:

    ```bash
    printf 'ANTHROPIC_API_KEY = "%s"\n' "$(printf %s "$KEY" | sed 's/\\/\\\\/g; s/"/\\"/g')" >> ~/.config/deskc/env.toml; unset KEY
    ```

4. Run a tool with the values in its environment, and list the names:

    ```bash
    deskc env run -- <tool>
    deskc config list
    ```

- The file is plain TOML: top-level `NAME = "value"` strings only. Names are `A-Z`, `0-9` and
  `_`. A table or a non-string is an error that names the file and the key, not the value. A
  syntax error names the file and the line.
- `deskc config list` prints names only. `deskc config get NAME` prints `set` or `not set` (exit
  0 or 1). `deskc config check` shows the file and its mode.
- `deskc env run` runs the command without a shell and returns its exit code.
- If `ANTHROPIC_API_KEY` is in the env file and `anthropic_api_key_file` is set too, the env file
  wins. `deskc config get anthropic_api_key_path` still prints the path.
- A repository's `deskc.toml` cannot hold an `env` table or an env file path.
- A value is never in a log line, a hub `/api/*` answer, an error message or `deskc config`
  output.

## Set the model a tool uses

One global setting says which Claude model a tool uses when it has no choice of its own. A model
id is not a secret.

1. Pick the id from the models page, for example `claude-sonnet-5-6`:
   <https://platform.claude.com/docs/en/about-claude/models/overview>
2. Add a `[model]` table to `~/.config/deskc/config.toml`. `default` is for every task. Any other
   name is one task, for example `explain`:

    ```toml
    [model]
    default = "claude-sonnet-5-6"
    explain = "claude-haiku-5-5"
    ```

3. Check it:

    ```bash
    deskc config get model.default
    deskc config get model.explain
    deskc config check
    ```

A tool reads it with `deskc.config.model("explain")`. It returns the task id if set, else
`default`, else `None`.

- A tool's own explicit choice beats both. The tool decides. deskc only supplies the fallback.
- Values are non-empty strings. Anything else is an error that names the file and the key.
- `deskc config get model.<task>` prints the id, or exits 1 when it is not set. `deskc config list`
  lists the model keys with their values.
- Any string is accepted. An id that is not in deskc's short list (`KNOWN_MODELS`) prints one
  warning to stderr per process, from `config check` and `model()`. It is not an error.
- The list can be out of date. It was read from the models page on 2026-12-22: `claude-fable-5-2`,
  `claude-opus-5-6`, `claude-sonnet-5-6`, `claude-haiku-5-5`, and the older `claude-opus-5-5`
  and `claude-sonnet-5-5`.
- A repository's `deskc.toml` cannot set `[model]`: a cloned repository must not choose what
  model a tool pays for.

## Agent tools

- `help`: what deskc can do. With no topic it lists the topics. With a topic (`documents`, `math`,
  `react`, `tables`, `slides`, `spaces`, `feedback`, ...) it returns that section of this README.
  Call it first.
- `list_artifacts`: the designs, their options and the documents.
- `get_choices`: what a person chose, and the state of every option.
- `propose_option`: add or replace one option as a full HTML page. Pass `width` (320 to 2560, for
  example 1280) so the board renders the page at that width and scales it to the window.
- `write_design_css`: one stylesheet shared by every option of a design. Options link it with
  `<link rel="stylesheet" href="shared.css">`. The board reloads the design's pages when it
  changes.
- `patch_option`: replace one exact piece of an option's HTML (`find` must match once), without
  sending the whole page again.
- `propose_url_option`: show a page of your running app as an option (an address on this
  computer, for example `http://localhost:5173/settings`). See Real pages below.
- `list_stories`, `propose_story_option`: show a real component from the project's catalog (see
  Component catalog below).
- `get_feedback`, `reply_feedback`, `wait_for_feedback`: the choices and notes that people left
  on the board (see Feedback below).
- `read_document`, `write_document`: pages to read, in markdown or HTML. `read_document` can
  return one part: the text under a heading, or one slide.
- `list_versions`, `name_version`, `restore_version`: the history of a document (see Document
  history). `read_document` takes `version` to read an older one.
- `lint_file`: check a markdown file of a space against the `[lint]` rules (see Lint rules).
- `add_space`: add a folder of the repository to `deskc.toml` as a space (see Files of the repository).
- `add_image`: copy a picture file in for a document.
- `point_at`: show on the board what the agent is looking at.

There is no tool to choose an option. Only a person chooses.

## Real pages

Use this when you want options that are the real app, not drawings. Run the app, then ask the
agent to compare its pages. The agent calls `propose_url_option` and the option shows the page in
a frame.

- The address must be on this computer (`localhost`, `127.0.0.1`, `[::1]` or `*.localhost`) and
  must not use the hub's port. Use `width` 1280 for a desktop page.
- The result lists warnings: nothing answers at the address, or the app sends `X-Frame-Options` or
  a `frame-ancestors` policy that refuses a frame.
- Cookies: a frame at `localhost` does not get the app's cookies, so a logged-in app shows its
  login page. Open the app as `<project>.localhost:<port>` (the same name as the board) and the
  cookies are sent.
- The page loads once. The app's own dev server reloads it.

## Component catalog

Use this when you want options that are real React components, not drawings. A catalog is a
running Storybook. deskc reads its story list and shows a story as an option.

1. Run `deskc catalog`. It finds the Storybook folder and prints the command to save it.
2. Save it: `deskc catalog --url http://localhost:6006 --dir apps/website`
3. Start the catalog with the command `deskc catalog` prints, for example
   `cd apps/website && pnpm run storybook`.
4. Ask the agent to compare stories. It calls `list_stories`, then `propose_story_option`.

```yaml
# product/deskc.yaml
catalog:
  url: http://localhost:6006
  dir: apps/website
  manager: pnpm   # only if the folder has no lockfile, or two
```

deskc stays Python. It does not run Node and it never installs or starts the catalog. It picks the
package manager from `manager`, then `packageManager` in `package.json`, then the lockfile. If it
cannot choose, it says so and you pass `--manager npm|pnpm|yarn|bun`.

A story option is a frame that points at the catalog's own server. The address must be on this
computer and not the hub's port. Story options do not get the shared stylesheet or the scroll
bridge, and they need the catalog to be running.

## Key features

- Live updates: a changed file reaches every open page in under half a second.
- A name chip at the top right for you (`Guest-xxx`) and for each other person who has the same
  project on screen.
- A sandboxed frame for each page. A script in a page cannot send data out of the browser or move
  its own frame to another address.
- A design file that cannot be read (no `view`) is listed as a problem on the board, and an option
  whose `url` is not on this computer shows an error and no frame. A symlink in `docs/` is never
  served.
- No other site can frame the board or a page (`frame-ancestors`), so a site cannot trick a click
  on Delete or Choose. The bare page of a document is given only to the board's frame and to the
  hub's own PDF export.
- An answer or a label from a document that runs its own code (HTML, or a `react` block) is not
  saved as yours: the board asks you to confirm an answer, and labels are off in such a document.
- Writes are atomic and names are checked, so an agent cannot write outside `product/`.

## Limits

- One server on `127.0.0.1`. Remote collaborators need a tunnel. There is no login.
- Saving a design rewrites its YAML file and drops its comments.
- Last write wins. A markdown or HTML document has a history to restore from.

## Links

- Docs: https://cardona-oss.gitlab.io/deskc/
- Source: https://gitlab.com/cardona-oss/deskc
- Changelog: https://gitlab.com/cardona-oss/deskc/-/blob/main/CHANGELOG.md

## Contributing

`uv sync && make install-hooks`, then `make check`. See [CONTRIBUTING.md](https://gitlab.com/cardona-oss/deskc/-/blob/main/CONTRIBUTING.md).

## License

MIT © 2026 Jorge Cardona (see [LICENSE](https://gitlab.com/cardona-oss/deskc/-/blob/main/LICENSE)).
