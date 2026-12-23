# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]
- Works with prodc 0.12: the dev pin is `prodc>=0.12,<0.13`, and the release counts are read from `milestones` or `releases` in `prodc status --json`.
- Safer board (patch 3 of the hardening issue, closes it): a document that runs its own code (an HTML document or a `react` block) can no longer record an answer as yours: the board asks you to confirm first, and label blocks are off in such a document. `/api/answer` and `/api/label` need the board's own header. `/api/*` carries `nosniff` and `Cross-Origin-Resource-Policy`, and the board page has a Content-Security-Policy.
- Safer board (patch 2 of the hardening issue): no other site can frame the board, a document, or an option page (`frame-ancestors`); only the board's own address may. A request for `?export=1` needs a token that only the hub's own PDF export holds. A request with no `Sec-Fetch-Dest` header (a script, an old browser) gets the wrapper, not the bare page.
- Safer board (patch 1 of the hardening issue): an option whose `url` is not on this computer is shown with an error and no frame, and a url option no longer gets `allow-forms`. A document gets the PDF read rule by its kind, not because its text names the viewer. A symlink in `docs/` or `docs/assets` is not served. A design file with no `view` is listed as a problem and the board still loads.
- The security issue on data sent out of a page is closed: every channel measured (16) is blocked, and the issue lists them with the test of each.
- A document or option page can no longer open a WebRTC connection (it sent UDP packets to any address). A test also checks that resource hints (preconnect, dns-prefetch, prefetch, prerender) open no connection.
- A document or option page can no longer move its own frame to another address (`location = url`, a link click, a meta refresh): the hub serves the page inside a wrapper frame that only allows that one page.
- The `prodc` space has a "Status" page: needs by state with a share, then the needs not delivered first, then the delivered ones, each linked.
- The `prodc` space has an "Issue board" (a table per status from the issue front matter, needs as links) and a "Plan" page (releases in order, shipped, delivered, and the current one from `prodc plan --json`). `milestones:` is read as well as `releases:`, and `shipped:` may be a date.
- The `prodc` space opens with a "Needs board": one row per need (state, proofs, open issues, last source) grouped by release with "12 of 20 delivered" on top, and a "Needs by state" page with the needs that are not delivered first. Release pages list their needs in the same table, and each need page links back to the board.
- The `prodc` space has a page per release (its needs as links with their state, shipped flag, delivered and total), and a need links to its releases. `prodc` now runs in a background thread: a page never waits for it and says "state loading" until the answer arrives.
- A repository with `prodc.toml` or `product/needs` gets a read-only `prodc` space with one page per need (text, sources with who, date and quote, proofs, release, issues, and the state when `prodc` is installed), made from the files and refreshed when they change. `help("prodc")` has the details.
- A document or option page cannot send data out of the browser (no fetch, image, WebSocket, beacon or link to another address): an untrusted document from a cloned repo cannot leak the board. A page may still use its own images, fonts and styles; an image or font from another site no longer loads.
- A `label` scheme may have more than 9 labels: the page then shows a search box (name, alias, path, small typos, recent labels, Alt+1 to Alt+9) instead of buttons, labels may have `aliases`, `parent`, `description` and `deprecated`, and an answer line adds `query`, `rank` and `source`.
- A `label` answer's `ms` now counts the time the item was visible: it no longer restarts when the block redraws (the hub's reply, G), and it pauses while the tab is hidden. It is capped at 30 s.
- In a `label` block, S skips an item (its own answer, not a label), a progress bar and a skipped count show how far you are, G hides the guidelines, and one `labeling` event per sitting (Done for now, 2 quiet minutes, or the last item) reaches `get_feedback`.
- A `label` block in a document: a person labels the rows of a `.jsonl` data file one at a time, keys 1 to 9 save at once and move on, Z undoes, the guidelines sit beside the item, and the block resumes at the first item with no answer. The answers go to an append-only JSONL file that only the hub writes. `help("labeling")` has the block, a scheme and a data file.
- `deskc.labels` stores labeling answers in an append-only JSONL file (last line per id wins, undo appends a line, a half-written last line is ignored, resume at the first id without a line) and loads a scheme of at most 9 labels with a merge map. No board block yet.
- `add_data` accepts `.jsonl` (one JSON object per line, a bad line is refused with its number), and `data("x.jsonl")` reads it as a list of rows.
- After a hub restart the board, PDF list and search answer at once: one background thread builds the search index, and the board shows "Searching is still being prepared: N of M" until it is ready (first PDF list on a large project: 1.4 s before, 0.00 s after).
- A page or board call no longer waits seconds behind a search index or a watcher pass: the hub gives the GIL to a waiting request every 0.5 ms, not 5 ms (605 file calls beside a busy thread: 2.3 s before, under 0.1 s after).
- A document page that is slow shows "Loading..." after 5 seconds, and one that does not load shows a message and a Retry button, never a blank pane.
- The board list carries an ETag: a page that already holds the list gets a 304 with no body.
- A browser that closes a page before it is sent no longer leaves a traceback in the hub log.
- A document page and the board list answer in about 15 ms, not 0.2 s per file listing, on a repository with 600 documents: the file list is kept until a file or folder changes.
- `[model]` in `~/.config/deskc/config.toml` sets the model a tool uses (`default` and one name per task): `deskc config get model.default`, `deskc config list` and `deskc config check` show it, and `deskc.config.model(task)` gives it to a tool. An id outside deskc's short list warns once and is still used.
- Keys and tokens go in `~/.config/deskc/env.toml` (mode 600, `NAME = "value"` lines): `deskc env run -- <tool>` gives them to a tool, `deskc config list` and `deskc config get NAME` show names and `set` / `not set`, never values.
- `anthropic_api_key_file` in `~/.config/deskc/config.toml` names the file with your Anthropic key (it must be mode 600), and `deskc config get anthropic_api_key_path` and `deskc config check` show it without printing the key.
- A long name in the document list wraps after a dot, not in the middle of a word.
- In a document a heading has more space above than below, and each h2 after the first heading has a thin rule above it.
- A paragraph that starts with `Uses:` or `Used by:` and holds only links is drawn small and grey, and `nothing in this project` is hidden, in every document.
- A search result in a document with headings shows the heading the words are under, and a press opens the document at that heading (`#doc/name/heading`).
- `recent = false` on a `[[space]]` of `deskc.toml` leaves its files out of "Recent" in the side panel.
- The contents list beside a document leaves out the repeated start of dotted names (`Bessel.Bracket.fpv` shows as `fpv`, the full name on hover), and a long name wraps instead of being cut off.
- In a space with `look = "declarations"`, a folded explanation keeps each formula on one line and now holds all its paragraphs, formulas and lists, and a shortened name draws its formula.
- An address with a heading (`#doc/name/heading`) goes to the heading on the first load too, also for a long file of a space that takes a while to draw.
- Your name chip (`Guest-xxx (you)`) is back at the top right, with a chip for each other person who has the same project on screen.
- A space with `look = "declarations"` in `deskc.toml` draws each theorem or definition as a numbered card with a short name, chips for what it uses, and long text and proofs folded.
- The Board canvas is gone: designs, documents and screenshots open from the list into the reading pane, and closing the pane shows an empty page (cards, dragging, zoom, **Fit**, live cursors and note badges on cards went with it).
- A link to a design (`#name` or `#name/option`) and a press in the list open it in the reading pane, with every option's name and note in tabs, the selected one large below and a **Choose** button.
- The address of a document carries its heading: `#doc/name/heading`. Following a link to a heading, or pressing a heading (a `#` shows on hover), puts that address in the address bar and copies it. Open it in a new tab and the document scrolls to the heading. Back returns to where you were.
- A ```lean code block (or ```lean4) is coloured: keywords, names, symbols like ∀ and →, numbers, comments. In the full-size view the **Copy** button no longer covers the end of a long line.
- Search finds words inside the text of a PDF and shows the page. The hub reads PDFs in the background with `pypdf` (now installed with deskc), up to 50 MB, 3,000 pages and 60 seconds each, and says when a PDF has no text, has a password or is broken.
- Search finds a word with a typo (`lisbn` finds Lisbon, `harbor` finds harbour). Matches in a title come first, then in a heading, then in the text, and with 2 or more words a document that misses one word is still listed, after the others. Searches on 5,000 documents take about 30 ms, and the first one is 2.5 times faster.
- In the Designs list, designs with no option chosen come first under "New", with a dot, and each design shows how long ago it changed. The others follow under "Earlier", newest first.
- The board finds folders of documents by itself (2 or more files, marked "found"), so `deskc.toml` is not needed to start. **Settings**, **Folders** has **Pin** and **Add folder**, which add a `[[space]]` to `deskc.toml` without changing the rest of the file. `[discover]` turns the search off or hides a folder, and the agent has `add_space`.
- `lint_file` now ends with "The file has N lint error(s). Fix them and run lint_file again.", and lint rules skip indented code blocks, as they skip fenced ones.
- A `[lint]` table in `deskc.toml` turns on named rules for documents (`no-todo`, `heading-levels`, `no-em-dash`, each `error`, `warn` or `off`). `write_document` and `patch_document` return a line for each problem, and the new `lint_file` tool checks a space file.
- The notebook look is a setting: in **Settings**, pick Warm, Dark code or Paper, and change the accent colour, code font, text font and text size. It changes the open notebook at once and prints light.
- A document can have a `chart` block: a line, bar, area or scatter chart from a data file, with a tooltip on hover, a legend that hides series, arrow keys, light and dark colours, and it prints.
- A document has a **History** button: versions grouped by day and author, a name for a version, a comparison with added and removed lines, and restore. The agent has `list_versions`, `name_version`, `restore_version` and `read_document` with `version`.
- A syntax error inside an arrow function component in a `react` block now shows its own line, not line 1.

- A broken `react` block now shows the line that failed (with a caret under a syntax error), and says to write `href` when the block uses `xlink:href`.
- The `:::` hint of `write_document` shows once for a document, not once for the opening line and again for the closing line.
- `write_document` adds a one-line hint, only when something looks wrong: a code block name that is a typo of `mermaid`, `react`, `table` or `ask`, an unknown `[!WORD]` alert, a line that starts with `:::`, or money drawn as math.
- `help("documents")` lists the names of the code blocks that deskc draws (`mermaid`, `react`, `table`, `ask`), from the same list the page uses.
- `patch_document` takes `section`: a heading (or a slide number) that limits the change to that part. A text that is in several parts is then found once. A wrong heading lists the headings.
- When `patch_document` or `patch_option` finds the text in more than one place, the error lists the line number and the text of each place, so you can add words to find the right one.
- The age in the document list ("12 h ago", "4 d ago") has a fixed width and is right-aligned, so the titles and the ages line up. A long title is still cut.
- The document list does not draw an empty "Documents" heading when every document is in a group or space.
- The first heading of the document list has space above it, away from the filter buttons.
- A git `commit-msg` hook (`make install-hooks`) refuses a commit message with a Co-Authored-By line.
- A Settings button on the board opens the last 200 lines of the hub log, with a Copy button, to send when something goes wrong.
- Scrolling sideways over a table or code block no longer triggers browser back/forward navigation on Mac.
- Each section in the document list (Recent, Documents, groups, spaces, Screenshots) sits on a grey band with a line above it, so the start and end of a section are visible at a glance.
- A "Recent" section at the top of the document list shows the 5 most recently modified documents from groups and spaces. It follows the filter, hides while searching, and opens and closes like group headings.
- In full screen, a Width button sits next to the Board button and opens the same Width menu. The choice takes effect right away.
- Fixed: the Documents heading shows the number of documents that match the active filter and search, not the total.
- `deskc start` starts the hub without opening a browser, from any folder, and prints its address. If a hub already runs, it prints the address and version.
- The list on the left has a button for each kind of document (Notes, Notebooks, PDF, Tables, Slides) and one for changed documents, each with a count. Group and space headings close and open. The browser remembers both.
- Many open tabs load together after a restart or an upgrade. The hub queues more connections and makes the board once for all the pages that ask, until a file changes.
- The board keeps loading when a file goes away while it is being read, as in a branch switch. The file is left out of the list, its page answers 404, and the page stops asking for it. A page that could not load tries again.
- A JSON Lines file (`.jsonl` or `.ndjson`) of a `deskc.toml` space opens as a table: one row per line, one column per key. A line that is not a JSON object is left out, and the page says how many and where the first one is.
- The list on the left can be made wider or narrower: drag its right edge, or select the edge with Tab and press the arrow keys. The browser remembers the width, and a double click on the edge restores the default.
- A notebook or table from a `deskc.toml` space reloads without a flash when its file changes or after a reconnect. The active sheet of a table is preserved on reload. While the file is mid-write (invalid JSON) the view keeps the last good page and updates when the write is done.
- The board stays fast when many tabs are open. Each browser holds one `EventSource` (leader tab via the Web Locks API, followers via `BroadcastChannel`). The `/api/board` endpoint returns all six lists in one request. File changes within one watcher pass arrive as one message so the page fetches once. Slow watcher passes (>100 ms) and slow requests (>500 ms) are logged to `hub.log`.
- A document has a **Full screen** button, and the `F` key does the same. The document opens full screen, to show it to other people. `Esc` or a small **Board** button in the top right corner comes back. A document with slides keeps its one-slide view and its arrow keys.
- The MCP has a `help` tool. An agent calls it to read what deskc can do: with no topic it lists the topics, with a topic (`documents`, `math`, `react`, `tables`, `slides`, `spaces`, `feedback`, ...) it returns that section of the README. `spaces` says how notebooks, PDF files and tables of a `deskc.toml` show on the board. The wheel carries a copy of the README for it, and the server instructions tell the agent to call `help` first.
- A document has a **Width** button next to **Aa**. It shows the current page width (`Width: Wide`) and opens a menu: Document, Narrow, Normal, Wide, Full, each with a small drawing of the page. Document is the width the author set (it was called Auto). **Aa** keeps only Style and Text. The menu works with the keyboard (arrows, Enter, Escape). On a narrow screen it says which widths have no effect. The choice already made is kept.
- Each notebook cell is its own card, so cells are clearly apart. In a code cell the code is on a grey band and the result is below it, behind a line. A text cell shows its rendered markdown, with a **Markdown** button that switches to the source and back. A table output (pandas) is a clean grid with a grey header row.
- A notebook looks like JupyterLab, read only. Code is in a box with an `In [n]:` prompt and a result has an `Out [n]:` prompt. An error has a pale red background. A table output (pandas) is drawn at the height of its content, with right-aligned numbers and thin row lines.

## [0.1.83]

- A document saves as a PDF file: the **Save PDF** button on the board, or `deskc export <document>` in a terminal (`-o` for the file, `--paper a4|letter`, `--style`). It uses the Chrome, Chromium or Edge on the computer, with no window, so it needs nothing new. The file has page numbers, formulas, diagrams and tables as in Print. Spreadsheets give every sheet and a slide deck gives one slide per page. The old **Print / PDF** button is now **Print** and still opens the dialog of your browser.

## [0.1.82]

- Diagrams (flowcharts, sequences and the rest) use a sans-serif font, a lighter grey outline and wider boxes, so labels take fewer lines and read at the size of the page text.

## [0.1.81]

- `.tex` files are not read any more. Formulas in markdown documents stay (see 0.1.80).

## [0.1.80]

- Math reads the other ways LaTeX writers put it: `\(x\)` in a line, `\[ ... \]` as a block, `\begin{align}` environments on their own lines, and `$$x$$` inside a line. Code is left alone.
- The lint step no longer fails on the new ruff rule for functions with many positional arguments.

## [0.1.78]

- `deskc restart` prints more: the old and the new version, each project with its documents, designs and folder, a mistake in its `deskc.toml`, the projects left out because they were empty, and the paths of the log and the settings file.

## [0.1.77]

- CSV, TSV and Excel files look like a spreadsheet: the grid fills the page and scrolls in one place, with column letters, row numbers, a bar that shows the text of the cell you click, and the sheets of a workbook as tabs at the bottom. Print gives every sheet.

## [0.1.76]

- A small table of a CSV, TSV or Excel file is as wide as its columns, not stretched across the page.

## [0.1.75]

- A space of `deskc.toml` can read Excel workbooks (`include = "*.xlsx"`): every sheet as a sortable table with a filter box, with the Excel row numbers. Dates, percents and decimals show as in Excel. The file is read safely: nothing runs, and a file that unpacks to a very large size is refused. No new package is needed.

## [0.1.74]

- A space of `deskc.toml` can read tables (`include = "*.csv"` or `"*.tsv"`): sorting, a filter box with a count, row numbers, and the cells as written. The separator and the encoding are found from the file, so a file from Excel opens as it is. A page draws the first 2,000 rows and says how many the file has.
- Text columns sort `item 2` before `item 10`.

## [0.1.73]

- A printed document has a white page and a narrower column of text (the same line length as the screen), so it reads like the page on screen. The grey background no longer prints.


## [0.1.72]

- Text the agent changed since you last read a document is marked with a pale highlight. The green block with a stripe is gone.

- Python 3.14 and 3.15 are tested and supported.

## [0.1.71]

- A space of `deskc.toml` can read Jupyter notebooks (`include = "*.ipynb"`): text cells, code with colours, and the saved outputs. Nothing runs. An HTML output shows in a frame without scripts.
- A space can read PDF files (`include = "*.pdf"`): pdf.js ships with deskc, the words can be selected and commented on. A site in the same browser cannot read your PDF files.

## [0.1.70]

- A `deskc.toml` at the root of a repository shows folders of the repository (such as `docs/adr`) as read-only documents, in a group of the left list. Nothing is copied. The agent cannot change them.

## [0.1.69]

- A new look that does not copy the Claude.ai paper: a stone-grey page and board, near-black text, one dark red accent instead of blue, and no coloured stripes.
- The text is Sans (Inter) by default, with serif headings. The Aa button now has Sans, Serif and Editorial.
- Notes (`> [!NOTE]`) are a small label between two thin lines. Quotes are indented italic with a quote mark. Code blocks, ask blocks and data tables use thin rules, not tinted boxes.
- The board is flat: square cards, no dot grid, no shadows, plain text badges.

## [0.1.68]

- The list on the left is cleaner: Inter type, the search box at the top with a `/` key hint, titles of up to two lines with the time since the change ("2 h ago"), counts at the right of the headings, and the agents folded at the bottom.
- Ask blocks, data tables and notes use the same sans font as the headings.

## [0.1.67]

- Documents read like an article: Source Serif 4 for the text, Inter for headings and tables, JetBrains Mono for code, and tables centred with a rule above and below.
- Captions: a paragraph `Table: words` above a table, and `Figure: words` below a picture or a diagram, become numbered captions.
- The Aa button has a Style row: Article, Editorial (a warm paper and Newsreader) and Sans. Text size is now relative to the style, and the margins are in pixels.

## [0.1.66]

- `deskc restart` stops the hub and starts it again.
- After you upgrade deskc, the hub restarts itself within 20 seconds, and open pages reload.

## [0.1.65]

- The reader's fonts ship with deskc (Source Serif 4, Inter, Newsreader, JetBrains Mono), so a page or a design option can link `/vendor/fonts/fonts.css`. Nothing is fetched from outside.

## [0.1.64]

- Print / PDF: a long table splits across pages with its header repeated, a figure or a heading is not left alone at the end of a page, pages are numbered, and the page title replaces the address in the header.

## [0.1.63]

- Search finds words in the text of all documents, ignoring case and accents. The list shows where, and a press opens the document at the first hit. Press `/` to start.

## [0.1.62]

- Documents are no longer cards on the canvas. Read them in the pane. The list shows their notes.
- The agent is still told what a document could not draw, even when you do not have it open.

## [0.1.61]

- Code blocks with a language are coloured and have a Copy button.

## [0.1.60]

- Documents can hold math: `$x^2$` in a line, `$$` for a block. It is drawn offline, and a formula that does not parse is shown in red and reported to the agent.

## [0.1.59]

- The browser's Back and Forward buttons walk the pages you opened.
- A narrow window shows the page full width, and the list is a drawer under **Contents**.
- A dot in the list marks a document with new parts.
- A tool that puts an option on the board returns a `See it` link that opens that option. The board opens on the option the agent is working on.

## [0.1.58]

- The library comes first: the list on the left opens a document, design or screenshot in a reading pane. The canvas is now **Board** in that list.
- A visit with no address opens the document the agent changed last, else the one you read last.
- A design has **Compare on board**, which shows all its options on the canvas.
- Esc no longer leaves a page. It only drops a pin.
- "All boards" is now "All projects".

## [0.1.57]

- A new default look for documents: clearer headings, a sans font, plain tables, a better line length.
- The Aa button in a document sets the text size and the margins (Auto, Narrow, Normal, Wide, Full).
- `write_document` takes `width` (narrow, normal, wide, full) for the default margins of a document.

## [0.1.56]

- An `ask` block puts a question in a document: the person picks an answer, presses Send, and the agent reads it with `get_feedback`.

## [0.1.55]

- Click a picture in a document to see it over the whole page: the wheel zooms, a drag moves, a double click switches between fit and full size, Esc closes.

## [0.1.54]

- Fix: a linked data file is not read, so a cloned repository cannot show a file of your computer.
- Fix: an open document reloads when its data file changes, and the agent is told about a broken table.
- Fix: a JSON number that is too large, or a very large integer, no longer breaks the page.
- Fix: sorting a number column that has text cells keeps them last.
- New: a `thousands: false` option for a table column such as a year. Quote a column name that is a number, yes or no.

## [0.1.53]

- New: documents of one piece of work can share a group, listed together in Contents.

## [0.1.52]

- New: a `table` block draws a data file as a table you can sort, filter and comment on, with totals.

## [0.1.51]

- New: data files (JSON or CSV) next to a document, read by its React blocks and scripts by name.

## [0.1.50]

- Fix: slides opened in their own tab could flicker between two slides without end.
- Fix: a small card could tell the agent that a React component drew nothing.

## [0.1.49]

- A `react` block is drawn again when its width changes, and fits the page when printed.
- The agent is told when a component draws nothing.
- Fix: a changed `react` block was not marked; a handled error showed as broken; the space key
  moved to the next slide instead of pressing a button.
- Fix: reading one part of a slide deck could include the next slide.

## [0.1.48]

- A ```` ```react ```` block in a document shows a live React component, with visx and parts of
  d3. In HTML pages and design options, use `<script type="text/react">`.

## [0.1.47]

- Bar, line and pie charts in a `mermaid` block use clear colours instead of very pale ones.

## [0.1.46]

- The agent is told when a document links to a document or a heading that is not there.
- Fix: reading one part of a document could return the wrong lines (slides, `C` next to `C++`).

## [0.1.45]

- The agent can read one part of a long document: the text under a heading, or one slide.
- Fix: a comment on words in a diagram was reported as gone after any rewrite.
- Fix: a link to a heading with its own id, or to the second heading of one name, did nothing.

## [0.1.44]

- When the agent rewrites a page and the words you commented on are gone, the agent is told.

## [0.1.43]

- The board opens where you left it: the same view, the same place in a document, the same slide.
  A document the agent rewrites while you read it no longer jumps to the top.
- A link to a heading works, in the same document (`#setup-steps`) and in another one
  (`guide.md#setup-steps`).
- Fix: only your press can change the document on screen. A page can no longer do it by script.
- Fix: the bar for an outside link shows the site first.

## [0.1.42]

- Fixed: pin numbers sat too high in a document with a diagram, until you scrolled.

## [0.1.41]

- Links between documents: `[words](other-name.md)` opens that document, with a **Back** button.
- Fixed: a link to an outside address no longer loads over the document. The board shows the
  address and you open it in a new tab.

## [0.1.40]

- Fixed: the **Zoom** button shows only in the full-size view, closing it keeps your place, and
  moving a zoomed diagram stays fast with many comments.
- Fixed: HTML slides with a diagram are no longer reported as too long because of the button.
- Fixed: a board page left open over an update still reports problems to the agent.

## [0.1.39]

- The Contents list shows the newest document first, with when it changed. A press opens it, and
  with four or more there is a search box.

## [0.1.38]

- **Zoom** on a diagram in a document: the wheel zooms, a drag moves it, Esc closes.
- Fixed: a pin's number no longer blocks clicks on what is under it.

## [0.1.37]

- The agent is also told when a design option's page has a script error, a broken diagram or a
  missing picture.

## [0.1.36]

- Fixed: an HTML document whose script or frame holds the text `<head>` no longer breaks on the
  board.

## [0.1.35]

- After writing a document or slides, the agent is told what the page could not draw: a broken
  diagram, a script error, a missing picture, a slide that is too long. A board page must be open.

## [0.1.34]

- New tool `patch_document`: the agent changes one part of a document or slides.
- A document that starts with a `---` line no longer loses its first lines or breaks the list.
- A tool that fails now answers with the error. Before, some errors stopped the agent's tools.

## [0.1.33]

- Diagrams: a `mermaid` code block is drawn, in documents and slides, without the network.
- Markdown is now GitHub style: task lists, strikethrough, footnotes, bare links, `> [!NOTE]`
  boxes, nested lists with 2 spaces, and lists or tables right under a line of text.
- A `javascript:` link in markdown is no longer live.

## [0.1.32]

- `deskc install` now sets deskc up for you, once, for all projects, so Claude Code no longer asks
  before it starts it. `--project` writes `.mcp.json` as before.

## [0.1.31]

- Slides. Ask the agent for slides (`write_document` with `slides`): one at a time, arrow keys,
  notes and pins say which slide, and **Print / PDF** gives one page per slide.

## [0.1.30]

- Pictures in documents. New tool `add_image` copies a PNG, JPEG or WebP file to
  `product/docs/assets/<document>/`, and the document shows it.

## [0.1.29]

- **Remove** a document from the board. Its file moves to `product/docs/.trash/`.
- A long document shows a list of its headings beside the text.
- **Print / PDF** opens the document on its own and starts printing.

## [0.1.28]

- What changed. When an agent rewrites a document, its card says **changed**, and the new and
  changed parts are marked in green until you have read it and closed it.

## [0.1.27]

- Comment on text. In a full-size document or HTML option, select words, type, press Enter. The
  agent receives the words, and they stay highlighted until it handles the note.

## [0.1.26]

- Documents can be HTML pages, for reports with charts: `write_document` takes `html`. A document
  has nothing to choose.
- Documents open full size, as one page to read, and take notes and pins. Each has its own link:
  `http://<project>.localhost:8765/#doc/<name>`.
- The **Open** button is now **Full size**. Two presses on a card's header do the same.
- Option and document pages run in their own origin also when opened directly, so a script in them
  cannot choose or write notes.

## [0.1.25]

- Screenshots. Paste or drop an image on the board to show it to the agent. It opens full size, and
  you can pin and write notes on it. The agent receives the file path. PNG, JPEG or WebP, up to
  10 MB. **Remove** deletes it. `product/shots/` is ignored by git unless you remove its
  `.gitignore`.
- A design can no longer be named `doc` or `shot`.

## [0.1.24]

- `on_event`: the hub runs your command when you choose an option or write a note, with the event
  as JSON on stdin, so another tool can wake an agent that is not waiting. Set it in
  `~/.config/deskc/config.yaml`. A project folder cannot set it.

## [0.1.23]

- Pins. In the full-size view, press **Pin** (or `P`), click a spot, and write your note. On an HTML
  option the agent receives the text and CSS selector of the element. On a story or app page it
  receives the position in the visible frame.
- An agent session started before this release does not see notes with a pin until it restarts.

## [0.1.22]

- The hub opens the board in your browser when an agent proposes an option or writes a document and
  no page of the project is open. At most once every 10 minutes per project. Not over SSH or
  without a display. `DESKC_NO_OPEN=1` turns it off.
- `?embed=1` shows only the canvas. `?focus=<design>/<option>` centers one card.

## [0.1.21]

- Real pages as options. New tool `propose_url_option` shows a page of the running app in a card,
  at an address on this computer. The result warns when nothing answers, when the app refuses to
  be framed, and when cookies will not reach a frame at `localhost`.

## [0.1.20]

- Every write result (`propose_option`, `write_document` and the other tools that change the
  board) ends with the board link, and the tool text tells the agent to give it to the person.
- A project is added to the hub on its first write, not when the agent starts. A folder where the
  agent only reads no longer shows up in the list.
- When the hub starts it drops projects with no design and no document, or whose folder is gone.

## [0.1.19]

- Component catalog. An agent can put a real component on the board: a story from the project's
  running Storybook. New tools `list_stories` and `propose_story_option`, and a new command
  `deskc catalog` that saves the address in `product/deskc.yaml`, checks that the catalog runs, and
  prints the exact command to start it (it never installs or starts anything).

## [0.1.18]

- Feedback to the agent. In the full size view a person can add a note or ask for changes on an
  option. The agent reads them with `get_feedback`, waits with `wait_for_feedback`, and answers with
  `reply_feedback`. A choice is also an event. Cards show a notes badge. Tool results tell the
  agent when feedback waits.

## [0.1.17]

- New agent tool `write_design_css`: one stylesheet for all options of a design, linked as
  `shared.css`. Options no longer resend the same CSS. The board reloads the design's pages when it
  changes. (#2)
- New agent tool `patch_option`: replace one exact piece of an option's HTML. `find` must match
  exactly once.

## [0.1.16]

- Fix: the **Choose** and **Open** buttons on a card did nothing with a real mouse. A press on a
  button started a canvas pan, which captured the pointer, so the button never got its click.
  A press on a button, link or field no longer starts a pan.

## [0.1.15]

- `deskc --version` prints the version.

## [0.1.14]

- A long option note no longer makes its card header tall. The note shows two lines (the whole
  note is in the tooltip and in the full size view), so the pages of all cards line up.

## [0.1.13]

- `propose_option` takes `width` (320 to 2560). The card renders the page at that width and scales
  it to fit, so a full desktop layout shows as a desktop layout. Without `width` nothing changes.
- New **Open** button on each option card: the option at full size, with tabs, arrow keys and the
  keys 1 to 9 to flip between the options of the design, **Choose** and **Esc** to close. (#1)

## [0.1.12]

- `deskc install` writes `uvx deskc@latest mcp`. Plain `uvx deskc mcp` keeps the first version it
  cached, so agents kept running old deskc. Run `deskc install` again in a project to update its
  entry.

## [0.1.11]

- The mouse wheel over a card scrolls the page inside it. Zoom is on the background, on a card
  header, or with Ctrl (a trackpad pinch). It no longer needs a double-click first.
- Document cards run scripts too (sandboxed, without access to the board), so they scroll the same
  way.

## [0.1.10]

- One hub per user on port 8765 replaces one board per folder. Each project is a board at
  `<name>.localhost:8765`, and `localhost:8765` lists them all. The address no longer changes.
- The project root is found from any sub-folder (`product/`, then `.git`).
- The hub refuses a `Host` that is not `localhost`, `127.0.0.1` or `*.localhost`, and a change
  from a page of another site (`Origin` check).
- New `deskc forget`. `deskc stop` stops the hub. `--port` is gone: use `DESKC_PORT`.
- The first start of the hub stops the per-folder boards of 0.1.9 and earlier.

## [0.1.9]

- A restarted board keeps its port. It used to move to the next port when the old one was still
  in TIME_WAIT.

## [0.1.8]

- A board that is older than the installed deskc is restarted by the agent's next tool call, so an
  update reaches a board that kept running. A newer board is left alone.

## [0.1.7]

- The page shows where the agent is: a cursor with its last action on the card it worked on, an
  outline on that card, and a chip in the header. A page that opens later sees it too.
- New agent tool `point_at`: the agent shows which card it is looking at before it changes it.
- New contents list on the left: designs with their options, and documents. Click one to jump
  to it. The Contents button hides it.

## [0.1.6]

- The board is its own background process. It keeps running when an agent exits, and the agent's
  tools start it again if it stopped.
- One port per project folder, the same every time. State and logs are in
  `~/.local/state/deskc/`.
- New `deskc open` (start the board and open it) and `deskc stop`. `list_artifacts` returns the
  board address.

## [0.1.5]

- Install no longer pulls the `mcp` package and its web stack (starlette, uvicorn, httpx,
  pydantic and about 40 more). The MCP server is now plain Python. deskc needs only `pyyaml` and
  `markdown`.

## [0.1.4]

- A card with no saved position now goes to the nearest free spot, so a new document or option
  never lands on top of another card.

## [0.1.3]

- `deskc install` adds deskc to `.mcp.json` and keeps the other servers.

## [0.1.2]

- `deskc serve` and `deskc mcp` log to stderr: where the board is, pages that join and leave, file
  changes, choices, moves, failed requests, and each agent tool call.

## [0.1.1]

- `deskc mcp` also starts the board (one command). `--port` and `--no-board` change it.
- README: install the MCP server with `claude mcp add --scope project deskc -- uvx deskc mcp`.

## [0.1.0]

- Initial release.
