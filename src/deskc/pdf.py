"""A PDF file of the repository as a page to read.

pdf.js ships with deskc, so it works offline. The page draws each sheet as a picture and lays
the text of the sheet over it, so a person can select words and comment on them. The file itself
is sent only to a page that holds the token of this run of the hub: a site in the same browser
cannot read a PDF of the repository.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from pathlib import Path

PDFJS_VERSION = "6.5.438"
PDFJS_FOLDER = Path(__file__).parent / "static" / "vendor" / f"pdfjs-{PDFJS_VERSION}"
PDFJS_URL = f"/vendor/{PDFJS_FOLDER.name}"
PDFJS_FILES = {
    f"{PDFJS_URL}/{path.name}": path for path in sorted(PDFJS_FOLDER.glob("*.mjs"))
}  # served by exact name, with the header that lets a page with no origin read them

_SECRET = secrets.token_bytes(16)  # new on every start of the hub
PDF_MARK = 'data-token=""'


def pdf_token(slug: str) -> str:
    """The token that lets a page read the PDF of ``slug``, until the hub stops."""
    return hmac.new(_SECRET, slug.encode(), hashlib.sha256).hexdigest()[:32]


def token_ok(slug: str, given: str) -> bool:
    """Whether ``given`` is the token of ``slug``."""
    return hmac.compare_digest(pdf_token(slug), given)


PDF_STYLE = """<style>
html{--measure:980px}
#deskc-pdf{margin:1.5em 0}
.pdf-page{position:relative;margin:0 0 14px;background:#fff;box-shadow:0 0 0 1px var(--line)}
.pdf-page canvas{display:block;width:100%;height:auto}
.pdf-page .textLayer{position:absolute;inset:0;overflow:clip;line-height:1;text-size-adjust:none;
  transform-origin:0 0;--min-font-size:1;--total-scale-factor:var(--scale-factor);
  --text-scale-factor:calc(var(--total-scale-factor)*var(--min-font-size));
  --min-font-size-inv:calc(1/var(--min-font-size));color-scheme:only light}
.pdf-page .textLayer :is(span,br){color:transparent;position:absolute;white-space:pre;cursor:text;
  transform-origin:0 0;user-select:text}
.pdf-page .textLayer>:not(.markedContent),.pdf-page .textLayer .markedContent span:not(.markedContent){
  --font-height:0;font-size:calc(var(--text-scale-factor)*var(--font-height));--scale-x:1;--rotate:0deg;
  transform:rotate(var(--rotate)) scaleX(var(--scale-x)) scale(var(--min-font-size-inv))}
.pdf-page .textLayer .markedContent{display:contents}
.pdf-page .textLayer ::selection{background:#9ec5fe99;color:transparent}
.pdf-page .textLayer .endOfContent{display:block;position:absolute;inset:100% 0 0;user-select:none}
.pdf-note{font:var(--table)/1.4 var(--tf);color:var(--mute)}
@media print{.pdf-page{break-inside:avoid;box-shadow:none;margin:0}}
</style>"""

PDF_DRAW = """
async function deskcDrawPdf(box, source) {
  const pdfjs = await import("__URL__/pdf.min.mjs");
  // A page with no origin of its own cannot start a worker, so pdf.js reads the pages in the page.
  pdfjs.GlobalWorkerOptions.workerSrc = new URL("__URL__/pdf.worker.min.mjs", location.href).href;
  const doc = await pdfjs.getDocument({ url: source }).promise;
  const printing = /[?&]print=1/.test(location.search);
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  const holders = [];
  const draw = async (holder) => {
    if (holder.dataset.drawn) return;
    holder.dataset.drawn = "1";
    const page = await doc.getPage(Number(holder.dataset.n));
    const scale = box.clientWidth / page.getViewport({ scale: 1 }).width;
    const viewport = page.getViewport({ scale });
    holder.style.aspectRatio = viewport.width + " / " + viewport.height;
    holder.style.setProperty("--scale-factor", scale);
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(viewport.width * ratio);
    canvas.height = Math.floor(viewport.height * ratio);
    holder.append(canvas);
    await page.render({ canvas, viewport, transform: ratio === 1 ? null : [ratio, 0, 0, ratio, 0, 0] }).promise;
    const layer = document.createElement("div");
    layer.className = "textLayer";
    holder.append(layer);
    await new pdfjs.TextLayer({ textContentSource: page.streamTextContent(), container: layer, viewport }).render();
  };
  const first = await doc.getPage(1);
  const size = first.getViewport({ scale: 1 });
  box.textContent = "";
  for (let n = 1; n <= doc.numPages; n++) {
    const holder = document.createElement("div");
    holder.className = "pdf-page";
    holder.dataset.n = n;
    holder.style.aspectRatio = size.width + " / " + size.height;
    box.append(holder);
    holders.push(holder);
  }
  if (printing) {
    for (const holder of holders) await draw(holder);
  } else {
    const seen = new IntersectionObserver((entries) => {
      for (const entry of entries) if (entry.isIntersecting) { seen.unobserve(entry.target); draw(entry.target); }
    }, { rootMargin: "800px 0px" });
    holders.forEach((h) => seen.observe(h));
    await draw(holders[0]);
  }
  dispatchEvent(new Event("deskc-drawn"));
}
"""

PDF_RUNNER = """<script>
__DRAW__
window.deskcReady = Promise.resolve(window.deskcReady).then(async () => {
  const box = document.getElementById("deskc-pdf");
  const note = (text) => { box.textContent = ""; const p = document.createElement("p"); p.className = "pdf-note"; p.textContent = text; box.append(p); };
  try {
    await deskcDrawPdf(box, location.pathname.replace(/\\.html$/, ".pdf") + "?t=" + box.dataset.token);
  } catch (err) {
    note("This PDF could not be shown: " + (err && err.message ? err.message : err));
    throw err;
  }
});
</script>"""


def pdf_fragment() -> str:
    """The body of a PDF's page: the place for its sheets, and the script that draws them."""
    holder = f'<div id="deskc-pdf" {PDF_MARK}></div>'
    return (
        PDF_STYLE + holder + PDF_RUNNER.replace("__DRAW__", PDF_DRAW).replace("__URL__", PDFJS_URL)
    )
