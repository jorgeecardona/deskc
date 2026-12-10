"""An ``ask`` block: a question in a document that the person answers with a press.

````markdown
```ask
question: Which database do we use?
type: choice
options: [Postgres, SQLite, Other]
```
````

``type`` is ``choice`` (one answer, the default) or ``multi`` (any number). ``id`` is optional: it
names the question for the agent, and defaults to a short hash of the question. The server draws
the form, so a comment can quote the question and a page without script still reads. A small
script sends the answer to the board when the person presses Send. The answer is one event in the
notes log (kind ``answer``).

The page is agent-written and may run script, so the server accepts an answer only if it is one
the document asks for: it re-reads the document and checks the value against the options.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass
from typing import Any, cast

import yaml

from deskc.reports import START

MAX_ASKS = 10
MIN_OPTIONS = 2
MAX_OPTIONS = 12
MAX_OPTION = 80
MAX_QUESTION = 300
TYPES = ("choice", "multi")
KEYS = {"question", "type", "options", "id"}
ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
BLOCK = re.compile(
    r"<pre\b[^>]*\bclass=[\"']?ask[\"']?[^>]*>(.*?)</pre>", re.IGNORECASE | re.DOTALL
)
ERROR_CLASS = "deskc-ask-error"
ERRORS = re.compile(rf'<p class="{ERROR_CLASS}">(.*?)</p>', re.DOTALL)
QUOTE = "Write an option that is a number, yes or no in quotes."


@dataclass(frozen=True)
class Ask:
    """One question of a document."""

    id: str
    question: str
    multi: bool
    options: tuple[str, ...]

    def accepts(self, choices: list[str]) -> bool:
        """Whether ``choices`` is an answer to this question: one option, or any set of them."""
        if len(set(choices)) != len(choices) or not set(choices) <= set(self.options):
            return False
        return self.multi or len(choices) == 1


def parse_ask(spec: object) -> Ask:
    """The question that block ``spec`` (loaded YAML) asks. Raises ``ValueError`` if it is wrong."""
    if not isinstance(spec, dict):
        raise ValueError("the block is a list of key: value, starting with question:")  # noqa: TRY004 (callers catch ValueError)
    given = {str(k): v for k, v in cast("dict[Any, Any]", spec).items()}
    unknown = sorted(set(given) - KEYS)
    if unknown:
        raise ValueError(f"unknown key {unknown[0]!r}: use question, type, options, id")
    question = given.get("question")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("question: is missing")
    question = question.strip()
    if len(question) > MAX_QUESTION:
        raise ValueError(f"the question is longer than {MAX_QUESTION} characters")
    kind = given.get("type", "choice")
    if kind not in TYPES:
        raise ValueError("type must be choice or multi: for words, a person writes a note")
    return Ask(
        _id(given.get("id"), question), question, kind == "multi", _options(given.get("options"))
    )


def _id(given: object, question: str) -> str:
    """The id the agent wrote, or a short hash of ``question``."""
    if given is None:
        return hashlib.sha256(question.encode()).hexdigest()[:8]
    if not isinstance(given, str) or not ID.match(given):
        raise ValueError("id is lowercase letters, digits and dashes, up to 40 characters")
    return given


def _options(found: object) -> tuple[str, ...]:
    """The options of a question. Raises ``ValueError`` on a bad list."""
    if not isinstance(found, list):
        raise ValueError("options: is a list of at least 2 options")  # noqa: TRY004 (callers catch ValueError)
    options = cast("list[object]", found)
    if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        raise ValueError(f"options: needs {MIN_OPTIONS} to {MAX_OPTIONS} options")
    for option in options:
        if not isinstance(option, str):
            raise ValueError(f"an option must be text. {QUOTE}")  # noqa: TRY004 (callers catch ValueError)
        if not option.strip() or "\n" in option or len(option) > MAX_OPTION:
            raise ValueError(f"an option is one line of 1 to {MAX_OPTION} characters")
    texts = tuple(cast("list[str]", options))
    if len(set(texts)) != len(texts):
        raise ValueError("two options are the same")
    return texts


def _load(block: str) -> Ask:
    """The question in the text of one ``ask`` block. Raises ``ValueError`` if it is wrong."""
    try:
        return parse_ask(yaml.safe_load(html.unescape(block)))
    except yaml.YAMLError as error:
        raise ValueError(str(error)) from error


def asks_of(page: str) -> list[Ask]:
    """The questions of a page before its blocks are drawn, in order. Broken ones are left out.

    A second question with the same id is left out too: it could not be told apart.
    """
    found: dict[str, Ask] = {}
    for match in BLOCK.finditer(page):
        try:
            ask = _load(match.group(1))
        except ValueError:
            continue
        found.setdefault(ask.id, ask)
    return list(found.values())[:MAX_ASKS]


def _error(message: str) -> str:
    return f'<p class="{ERROR_CLASS}">{html.escape(message)}</p>'


def _form(ask: Ask) -> str:
    kind = "checkbox" if ask.multi else "radio"
    name = html.escape(ask.id, quote=True)
    choices = "".join(
        f'<label><input type="{kind}" name="{name}" value="{html.escape(o, quote=True)}"> '
        f"{html.escape(o)}</label>"
        for o in ask.options
    )
    return (
        f'<div class="deskc-ask" role="group" data-ask="{name}"'
        f' data-multi="{int(ask.multi)}" aria-label="{html.escape(ask.question, quote=True)}">'
        f'<p class="deskc-ask-q">{html.escape(ask.question)}</p>{choices}'
        '<p class="deskc-ask-bar"><button type="button">Send</button>'
        '<span class="deskc-ask-state"></span></p></div>'
    )


def draw_asks(page: str) -> str:
    """``page`` with each ``ask`` block drawn as a form.

    A block that cannot be drawn becomes a visible error, which ``ask_errors`` finds.
    """
    seen: set[str] = set()

    def one(found: re.Match[str]) -> str:
        try:
            ask = _load(found.group(1))
        except ValueError as error:
            return _error(str(error))
        if ask.id in seen:
            return _error(f"two questions have the id {ask.id!r}: write an id: for one of them")
        if len(seen) >= MAX_ASKS:
            return _error(f"a document has at most {MAX_ASKS} questions")
        seen.add(ask.id)
        return _form(ask)

    return BLOCK.sub(one, page)


def has_ask(page: str) -> bool:
    """Whether a page has a drawn question, for the script that sends the answer."""
    return 'class="deskc-ask"' in page


def ask_errors(page: str) -> list[str]:
    """The reasons the questions of a drawn page could not be drawn."""
    return [html.unescape(m) for m in ERRORS.findall(page)]


def with_answers(page: str, answers: dict[str, list[str]]) -> str:
    """``page`` with the person's newest answers first, so the form shows them. "" ones add nothing."""
    if not answers or not has_ask(page):
        return page
    text = json.dumps(answers, ensure_ascii=False, separators=(",", ":"))
    text = text.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    found = START.match(page)  # after the charset, which the browser looks for early
    cut = found.end() if found else 0
    return page[:cut] + f"<script>window.deskcAnswers={text};</script>" + page[cut:]


ASK_RUNNER = """<style>
.deskc-ask{margin:16px 0;padding:12px 0;border:0;border-top:1px solid var(--ink,#17191b);
  border-bottom:1px solid var(--line,#c8cbc4);border-radius:0;background:none;
  font:15px/1.4 var(--sans,system-ui);color:var(--ink,#17191b)}
.deskc-ask-q{margin:0 0 8px;font-weight:600}
.deskc-ask label{display:block;padding:4px 0;cursor:pointer}
.deskc-ask input{margin-right:8px}
.deskc-ask-bar{margin:8px 0 0;display:flex;gap:12px;align-items:center}
.deskc-ask button{font:inherit;padding:4px 14px;border:1px solid var(--ink,#17191b);border-radius:2px;
  background:var(--ink,#17191b);color:#fff;cursor:pointer}
.deskc-ask button:disabled{background:none;border-color:var(--line,#c8cbc4);color:#8a8e8b;cursor:default}
.deskc-ask-state{color:var(--mute,#575c5a);font-size:13px}
.deskc-ask-error{color:#b42318}
/* A card on the canvas is for looking: the answer is given in the full-size view. */
html:not([data-deskc-full]) .deskc-ask{pointer-events:none}
@media print{.deskc-ask-bar{display:none}}
</style>
<script>
(() => {
const root = document.documentElement;
const alone = parent === window;  // opened on its own, there is no board to hear the answer
if (alone) root.setAttribute("data-deskc-full", "");
addEventListener("message", (e) => {
  if (e.source === parent && e.data?.deskc === "pins") root.setAttribute("data-deskc-full", "");
});
const known = window.deskcAnswers || {};
const same = (a, b) => !!a && !!b && a.length === b.length && a.every((x) => b.includes(x));
const forms = new Map();
for (const form of document.querySelectorAll(".deskc-ask")) {
  const id = form.dataset.ask;
  const multi = form.dataset.multi === "1";
  const inputs = [...form.querySelectorAll("input")];
  const button = form.querySelector("button");
  const state = form.querySelector(".deskc-ask-state");
  const f = { sent: Object.hasOwn(known, id) ? known[id] : null, waiting: false };
  const chosen = () => inputs.filter((i) => i.checked).map((i) => i.value);
  const refresh = () => {
    const now = chosen();
    const idle = multi ? !f.sent || !same(now, f.sent) : now.length && !same(now, f.sent);
    button.disabled = alone || f.waiting || !idle;
    if (!f.waiting && !f.note) state.textContent = f.sent ? `Sent: ${f.sent.join(", ") || "none"}` : alone ? "Open this document on the board to answer." : "";
  };
  f.show = (note) => { f.note = note; if (note) state.textContent = note; refresh(); };
  if (f.sent) for (const i of inputs) i.checked = f.sent.includes(i.value);
  for (const i of inputs) i.addEventListener("change", () => { f.note = ""; refresh(); });
  button.addEventListener("click", () => {
    f.waiting = true;
    f.show("Sending...");
    parent.postMessage({ deskc: "answer", ask: id, choices: chosen() }, "*");
  });
  forms.set(id, { f, chosen, refresh });
  refresh();
}
addEventListener("message", (e) => {
  if (e.source !== parent || e.data?.deskc !== "answered") return;
  const one = forms.get(e.data.ask);
  if (!one) return;
  one.f.waiting = false;
  if (e.data.ok) one.f.sent = e.data.choices;
  one.f.show(e.data.ok ? "" : String(e.data.message || "The answer was not sent.").slice(0, 200));
  one.refresh();
});
})();
</script>"""
