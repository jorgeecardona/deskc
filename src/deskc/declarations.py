"""The look of a space with ``look = "declarations"``: each declaration is a card (DK-27).

A declaration is a heading of level 2 or lower whose own section has a paragraph
``kind: X, path:line``. It reads one card after another, numbered by kind like a math article.
No new markdown: the same file reads as plain markdown everywhere else.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from html.parser import HTMLParser

from markdown_it.token import Token

from deskc.render import captions, markdown_tokens, tokens_html
from deskc.sections import anchor

KIND_LINE = re.compile(r"^kind: (?P<kind>[A-Za-z][A-Za-z -]*?), (?P<at>\S+:\d+)$")
EXPLANATION = "Explanation (agent-written, not checked):"
RELATIONS = ("Uses", "Used by")
NOTHING = "nothing in this project"
LONG_EXPLANATION = 170  # characters: about 2 lines of the article width
CHIPS_SHOWN = 8

# The words of a kind, when they are not the kind with a capital, and the colour it takes.
LABELS = {"def": "Definition", "abbrev": "Abbreviation"}
COLOURS = {
    "theorem": "blue",
    "lemma": "blue",
    "proposition": "blue",
    "corollary": "blue",
    "def": "green",
    "definition": "green",
    "abbrev": "green",
    "structure": "purple",
    "class": "purple",
    "inductive": "purple",
    "instance": "amber",
    "axiom": "red",
}

CSS = """<style>
html{--measure:800px; --font:var(--serif)}
.deskc-decl{--kind:#5b6477;--tint:#eef0f3;border:1px solid var(--line);border-left:5px solid var(--kind);
  border-radius:8px;background:#fff;padding:14px 22px 6px;margin:0 0 20px}
.deskc-blue{--kind:#2457d6;--tint:#e8eefc} .deskc-green{--kind:#12653d;--tint:#e3f3e9}
.deskc-purple{--kind:#6a3fb5;--tint:#efe9fa} .deskc-amber{--kind:#8a5200;--tint:#fbefdc}
.deskc-red{--kind:#a3261b;--tint:#fbe9e7}
.deskc-decl .deskc-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 10px;margin:0 0 .6em;
  font:600 1.05em/1.35 var(--font);font-style:normal}
.deskc-badge{font-size:.82em;padding:1px 8px;border-radius:4px;background:var(--tint);color:var(--kind);white-space:nowrap}
.deskc-name{font-family:var(--mono);font-size:.92em;min-width:0;overflow-wrap:anywhere}
.deskc-prefix{display:none}
.deskc-src{margin-left:auto;font:400 .72em var(--sans);color:var(--mute);overflow-wrap:anywhere}
.deskc-statement pre{font-size:.95em;line-height:1.65;background:#f7f8fa;border:0;border-radius:6px;
  padding:14px 16px;margin:.6em 0 1em;white-space:pre-wrap;overflow-wrap:break-word}
.deskc-expl{margin:0 0 .8em}
.deskc-expl p,.deskc-expl ul,.deskc-expl ol{margin:0 0 .5em}
.deskc-label{display:block;font:600 .78em var(--sans);color:var(--mute)}
details.deskc-expl summary{display:block;cursor:pointer;list-style:none;margin:0 0 .5em}
details.deskc-expl summary::-webkit-details-marker{display:none}
.deskc-lead{display:block}
details.deskc-expl:not([open]) .deskc-lead{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
details.deskc-expl summary::after{content:"more";font:.78em var(--sans);color:var(--kind);text-decoration:underline}
details.deskc-expl[open] summary::after{content:none}
details.deskc-expl[open] .deskc-label::after{content:"less";margin-left:8px;font-weight:400;color:var(--kind);text-decoration:underline}
.deskc-proof{margin:0 0 .8em}
.deskc-proof summary{cursor:pointer;font:600 .8em var(--sans);color:var(--mute)}
.deskc-rel{display:flex;flex-wrap:wrap;align-items:baseline;gap:5px;margin:0 0 .6em;font:.8em/1.6 var(--sans)}
.deskc-rel b{min-width:4.6em;font-weight:600;color:var(--mute)}
.deskc-rel a{font-family:var(--mono);font-size:.92em;text-decoration:none;border:1px solid var(--line);
  border-radius:11px;padding:0 8px;overflow-wrap:anywhere}
.deskc-none{color:var(--mute)}
.deskc-more{display:contents}
.deskc-more summary{display:inline-block;cursor:pointer;list-style:none;color:var(--kind);text-decoration:underline}
.deskc-more[open] summary{display:none}
.deskc-more::details-content{display:contents}
.deskc-more:not([open])::details-content{display:none}
[data-deskc=contents] button[data-kind]{border-left:3px solid var(--kind);padding-left:8px;margin:1px 0}
[data-deskc=contents] button[data-kind=blue]{--kind:#2457d6} [data-deskc=contents] button[data-kind=green]{--kind:#12653d}
[data-deskc=contents] button[data-kind=purple]{--kind:#6a3fb5} [data-deskc=contents] button[data-kind=amber]{--kind:#8a5200}
[data-deskc=contents] button[data-kind=red]{--kind:#a3261b} [data-deskc=contents] button[data-kind=grey]{--kind:#5b6477}
@media print{
  .deskc-decl{border-radius:0;padding:8px 14px 2px}
  .deskc-head,.deskc-statement{break-after:avoid}
  details.deskc-expl summary::after,details.deskc-expl .deskc-label::after{content:none !important}
  .deskc-statement pre{font-size:9.5pt}
}
</style>
"""


@dataclass(frozen=True)
class Card:
    """One declaration: where it is in the tokens and what its heading says."""

    start: int  # the heading_open token
    end: int  # the first token after its section
    kind_at: int  # the paragraph_open token of the "kind:" line
    kind: str
    location: str
    name: str  # the words of the heading
    ident: str  # the id of the heading, as GitHub names it
    label: str = ""  # "Theorem 3."
    short: str = ""

    @property
    def colour(self) -> str:
        """The colour name of the kind."""
        return COLOURS.get(self.kind.lower(), "grey")


def _words(inline: Token) -> str:
    return "".join(c.content for c in inline.children or ())


def find_cards(tokens: Sequence[Token]) -> list[Card]:
    """The declarations of a document, numbered by kind in reading order, with short names."""
    heads = [i for i, t in enumerate(tokens) if t.type == "heading_open"]
    foot = next((i for i, t in enumerate(tokens) if t.type == "footnote_block_open"), len(tokens))
    seen: Counter[str] = Counter()
    numbers: Counter[str] = Counter()
    cards: list[Card] = []
    title = ""
    for at, start in enumerate(heads):
        name = _words(tokens[start + 1])
        link = anchor(name)
        ident = f"{link}-{seen[link]}" if seen[link] else link
        seen[link] += 1
        if tokens[start].tag == "h1":
            title = title or name
            continue
        if tokens[start].level:
            continue  # a heading in a quote or a list
        end = heads[at + 1] if at + 1 < len(heads) else foot
        for i in range(start + 3, end):
            if tokens[i].type != "paragraph_open" or tokens[i].level:
                continue
            found = KIND_LINE.match(tokens[i + 1].content)
            if found:
                kind = found["kind"]
                label = LABELS.get(kind.lower(), kind[:1].upper() + kind[1:])
                numbers[label] += 1
                cards.append(
                    Card(
                        start,
                        end,
                        i,
                        kind,
                        found["at"],
                        name,
                        ident,
                        f"{label} {numbers[label]}.",
                    )
                )
                break
    shorts = short_names([c.name for c in cards], title)
    return [replace(card, short=short) for card, short in zip(cards, shorts, strict=True)]


def short_names(names: Sequence[str], title: str = "") -> list[str]:
    """Each name without the prefix the page repeats.

    Prefixes are the page's title and its endings when it is a dotted name (``A.B.C``: ``A.B.C.``,
    ``B.C.``, ``C.``), its first part (``A.``), and a dotted prefix of more than half of the
    names. The longest one that fits is left out. Two names that would become equal stay whole.
    """
    prefixes: set[str] = set()
    parts = title.split(".")
    if len(parts) > 1 and not any(c.isspace() for c in title):
        prefixes.update(".".join(parts[i:]) + "." for i in range(len(parts)))
        prefixes.add(parts[0] + ".")
    shared: Counter[str] = Counter()
    for name in names:
        pieces = name.split(".")
        shared.update(".".join(pieces[:i]) + "." for i in range(1, len(pieces)))
    prefixes.update(p for p, n in shared.items() if n > 1 and n * 2 > len(names))
    longest = sorted(prefixes, key=len, reverse=True)
    short = [
        next((n[len(p) :] for p in longest if n.startswith(p) and len(n) > len(p)), n)
        for n in names
    ]
    full_of: dict[str, set[str]] = {}
    for name, cut in zip(names, short, strict=True):
        full_of.setdefault(cut, set()).add(name)
    return [name if len(full_of[cut]) > 1 else cut for name, cut in zip(names, short, strict=True)]


# A heading that is one dotted identifier, such as ``Bessel.Bracket.fpv``: no spaces, at least one
# dot, and no part starts with a digit (so ``v1.2`` is not one).
DOTTED = re.compile(r"[^\W\d][\w'\u2019\u2032?!]*(\.[^\W\d][\w'\u2019\u2032?!]*)+")
# ``server.py`` is the name of a file, not a name under ``server``.
FILE_ENDINGS = frozenset(
    [
        "c",
        "cpp",
        "css",
        "csv",
        "go",
        "h",
        "html",
        "ipynb",
        "js",
        "json",
        "jsx",
        "lean",
        "lock",
        "md",
        "pdf",
        "py",
        "rs",
        "sh",
        "sql",
        "toml",
        "ts",
        "tsx",
        "txt",
        "xlsx",
        "yaml",
        "yml",
    ]
)


def _is_dotted(name: str) -> bool:
    if not DOTTED.fullmatch(name):
        return False
    parts = name.split(".")
    first, *rest = parts
    return not (first and len(rest) == 1 and rest[0].lower() in FILE_ENDINGS)


class _Headings(HTMLParser):
    """The words of the title and of each ``h2`` and ``h3`` of a page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.names: list[str] = []
        self._tag = ""
        self._words: list[str] = []
        self._skip = False  # a declaration card has its short name already

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("h1", "h2", "h3"):
            self._tag, self._words = tag, []
            self._skip = any(name == "data-short" for name, _ in attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag != self._tag:
            return
        text = "".join(self._words).strip()
        if tag == "h1":
            self.title = self.title or text
        elif not self._skip:
            self.names.append(text)
        self._tag = ""

    def handle_data(self, data: str) -> None:
        if self._tag:
            self._words.append(data)


def short_headings(page: str) -> dict[str, str]:
    """The ``h2`` and ``h3`` headings of a page that the contents list can shorten.

    Only a heading that is one dotted identifier is shortened, by the rule of ``short_names``.
    A sentence, a version such as ``v1.2`` and a file name stay as they are.
    """
    if page.count("<h2") + page.count("<h3") < 1:
        return {}
    parser = _Headings()
    parser.feed(page)
    parser.close()
    names = list(dict.fromkeys(n for n in parser.names if _is_dotted(n)))
    title = parser.title if _is_dotted(parser.title) else ""
    return {n: s for n, s in zip(names, short_names(names, title), strict=True) if n != s}


def _inline(children: list[Token], env: dict[str, str]) -> str:
    return tokens_html([Token("inline", "", 0, children=children)], env)


def _strip_start(children: list[Token], prefix: str) -> list[Token] | None:
    """``children`` without ``prefix`` at their start, or None when they do not start with it."""
    if not children or children[0].type != "text" or not children[0].content.startswith(prefix):
        return None
    first = children[0].copy(content=children[0].content.removeprefix(prefix).lstrip())
    return [first, *children[1:]]


def _links(children: list[Token]) -> list[list[Token]] | None:
    """The links of a list "[a](x), [b](y)", or None when the text holds anything else."""
    links: list[list[Token]] = []
    open_link: list[Token] = []
    for token in children:
        if open_link:
            open_link.append(token)
            if token.type == "link_close":
                links.append(open_link)
                open_link = []
        elif token.type == "link_open":
            open_link = [token]
        elif not (token.type == "softbreak" or token.content.strip() in ("", ",")):
            return None
    return links if links and not open_link else None


def _ends_explanation(tokens: Sequence[Token], at: int) -> bool:
    """Whether the statement or a list of relations starts at ``tokens[at]``."""
    token = tokens[at]
    if token.level:
        return False
    if token.type in ("fence", "code_block"):
        return True
    return token.type == "paragraph_open" and any(
        _strip_start(list(tokens[at + 1].children or ()), f"{label}:") is not None
        for label in RELATIONS
    )


def _explanation(tokens: Sequence[Token], env: dict[str, str]) -> str:
    """The explanation: its first paragraph, which has the label, and the blocks that follow."""
    inline = tokens[1]
    lead = _strip_start(list(inline.children or ()), EXPLANATION) or []
    first = (
        f'<b class="deskc-label">{EXPLANATION}</b> '
        f'<span class="deskc-lead">{_inline(lead, env)}</span>'
    )
    rest = tokens_html(tokens[3:], env)
    length = len(inline.content) - len(EXPLANATION)
    length += sum(len(t.content) for t in tokens[3:])
    if length > LONG_EXPLANATION:
        return (
            f'<details class="deskc-fold deskc-expl"><summary>{first}</summary>\n{rest}</details>\n'
        )
    if rest:
        return f'<div class="deskc-expl"><p>{first}</p>\n{rest}</div>\n'
    return f'<p class="deskc-expl">{first}</p>\n'


def _relation(inline: Token, env: dict[str, str]) -> str | None:
    for label in RELATIONS:
        rest = _strip_start(list(inline.children or ()), f"{label}:")
        if rest is None:
            continue
        links = _links(rest)
        if links:
            chips = [_inline(link, env) for link in links]
            shown = len(chips) if len(chips) <= CHIPS_SHOWN + 1 else CHIPS_SHOWN
            body = " ".join(chips[:shown])
            if shown < len(chips):
                body += (
                    f' <details class="deskc-fold deskc-more"><summary>+{len(chips) - shown} more'
                    f"</summary>{' '.join(chips[shown:])}</details>"
                )
        elif "".join(c.content for c in rest).strip() == NOTHING:
            body = f'<span class="deskc-none">{NOTHING}</span>'
        else:
            return None
        return f'<div class="deskc-rel"><b>{label}</b> {body}</div>\n'
    return None


def _head(card: Card, tokens: Sequence[Token], env: dict[str, str]) -> str:
    tag = tokens[card.start].tag
    inline = tokens[card.start + 1]
    name = tokens_html([inline], env)
    if card.short != card.name and card.name.endswith(card.short):
        prefix = card.name[: -len(card.short)]
        rest = _strip_start(list(inline.children or ()), prefix)
        if rest is not None:  # the rest keeps its formulas and code
            name = f'<span class="deskc-prefix">{html.escape(prefix)}</span>{_inline(rest, env)}'
    return (
        f'<{tag} id="{html.escape(card.ident)}" class="deskc-head" data-kind="{card.colour}" '
        f'data-short="{html.escape(card.short)}">'
        f'<span class="deskc-badge">{html.escape(card.label)}</span> '
        f'<span class="deskc-name" title="{html.escape(card.name)}">{name}</span> '
        f'<span class="deskc-src">{html.escape(card.location)}</span></{tag}>\n'
    )


def _card(card: Card, tokens: Sequence[Token], env: dict[str, str]) -> str:
    out = [f'<section class="deskc-decl deskc-{card.colour}">\n', _head(card, tokens, env)]
    plain: list[Token] = []  # tokens drawn as markdown draws them, collected between the parts
    stated = False
    i = card.start + 3  # after heading_open, inline, heading_close

    def flush() -> None:
        out.append(tokens_html(plain, env))
        plain.clear()

    while i < card.end:
        token = tokens[i]
        if i == card.kind_at:
            i += 3
            continue
        after = i > card.kind_at and token.level == 0
        if after and token.type in ("fence", "code_block"):
            flush()
            code = tokens_html([token], env)
            if not stated:
                out.append(f'<div class="deskc-statement">{code}</div>\n')
                stated = True
            else:
                words = "Proof" if card.colour == "blue" else "Code"
                out.append(
                    f'<details class="deskc-fold deskc-proof"><summary>{words}</summary>'
                    f"{code}</details>\n"
                )
        elif after and token.type == "paragraph_open":
            inline = tokens[i + 1]
            if _strip_start(list(inline.children or ()), EXPLANATION) is not None:
                end = i + 3
                while end < card.end and not _ends_explanation(tokens, end):
                    end += 1
                flush()
                out.append(_explanation(tokens[i:end], env))
                i = end
                continue
            drawn = _relation(inline, env)
            if drawn:
                flush()
                out.append(drawn)
                i += 3
                continue
            plain.append(token)
        else:
            plain.append(token)
        i += 1
    flush()
    out.append("</section>\n")
    return "".join(out)


def declarations_html(text: str) -> str:
    """Markdown as HTML with each declaration as a card. Text with none is drawn as always."""
    env: dict[str, str] = {}
    tokens = markdown_tokens(text, env)
    cards = find_cards(tokens)
    if not cards:
        return captions(tokens_html(tokens, env))
    out = [CSS]
    done = 0
    for card in cards:
        out.append(tokens_html(tokens[done : card.start], env))
        out.append(_card(card, tokens, env))
        done = card.end
    out.append(tokens_html(tokens[done:], env))
    return captions("".join(out))


def open_folds(page: str) -> str:
    """The page with every fold of its cards open, for print and PDF."""
    return page.replace('<details class="deskc-fold ', '<details open class="deskc-fold ')
