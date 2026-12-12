#!/usr/bin/env python3
"""Convert a Markdown file to a print-ready PDF (pandoc + xelatex) or Word docx.

Usage:
    md2all INPUT.md [-o OUTPUT.pdf|OUTPUT.docx] [--to pdf|docx] [--no-toc] [--title TITLE]

A leading "# Title" line is promoted to the document title page (not left as
a numbered "1 Title" section) unless --title overrides it or --keep-h1 is
passed. Section numbering is off by default since these research notes
number their own "## 1. ..." headings by hand; pass --number-sections for
docs that don't.

Requires `pandoc` and a TeX distribution providing `xelatex` on PATH.
Pass `-o OUT.docx` (or `--to docx`) for a Word document instead; that needs
only pandoc (plus Chrome, pdfcrop and pdftoppm when the file has Mermaid).

Citations: `[@key]` citations are resolved with pandoc's citeproc when a
bibliography is found -- `--bibliography FILE` (repeatable), a `bibliography:`
key in the front matter, or, if the text cites anything, a .bib file next to
the input: INPUT.bib, INPUT_References.bib, references.bib, or the only .bib
in the folder. `--csl STYLE.csl` picks a citation style (default:
Vancouver, numbered [1], bundled in assets/vancouver.csl); `--no-citeproc` turns this off.

Zotero (docx default): for Word output, `[@key]` citations become live Zotero
fields when Zotero desktop with Better BibTeX is running, using Better
BibTeX's pandoc filter `zotero.lua` (downloaded once to ~/.cache/md2all;
override with $MD2ALL_ZOTERO_LUA). Press Zotero -> Refresh in Word once to
fill them in. Keys must be pinned Better BibTeX keys. If Zotero is not
running, md2all warns and falls back to citeproc (plain-text citations).
`--citations zotero|citeproc|none` forces a mode.

Self-labelled captions: when captions already start with "Figure N" /
"Table N" (as hand-numbered reports do), the automatic LaTeX label is
switched off for that kind, so the PDF never shows "Figure 1: Figure 1. ...".
pandoc's docx writer adds no caption numbers by default, so docx is unaffected.

```mermaid blocks are rendered to vector PDF via headless Chrome + mermaid.js
(downloaded once to ~/.cache/md2all; override with $MD2ALL_MERMAID_JS) and
cropped with `pdfcrop`. Set $MD2ALL_CHROME to pick a browser binary.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = PACKAGE_DIR.parent.parent / "assets"
PREAMBLE = ASSETS_DIR / "preamble.tex"
FIGURE_HEIGHT_FILTER = ASSETS_DIR / "figure_height.lua"
# NLM/Vancouver (Citing Medicine 2nd ed., citation-sequence), CC BY-SA 3.0,
# from https://www.zotero.org/styles/vancouver (retrieved 2026-12-10).
DEFAULT_CSL = ASSETS_DIR / "vancouver.csl"
OUTPUT_FORMATS = ("pdf", "docx")
# Default image height cap in the PDF, as percent of the text height, so that a
# figure and its caption fit on one page. Override per image with {height=...}.
DEFAULT_FIGURE_HEIGHT = 60

# Captions that carry their own number, e.g. "![**Figure 3.** ...](f.png)" or
# ": Table 2. ..." / "Table: Table 2. ...". Bold/italic markers are allowed.
# Pandoc citation, e.g. [@irena2025] or @irena2025; not e-mail addresses.
CITATION_RE = re.compile(r"(?:^|[\s\[(;-])@[A-Za-z0-9_][\w:.#$%&+?<>~/-]*")
FRONT_MATTER_BIB_RE = re.compile(r"\A---\s*\n.*?^(?:bibliography|references)\s*:.*?^(?:---|\.\.\.)\s*$",
                                 re.DOTALL | re.MULTILINE)

# An optional leading anchor ([]{#id}, after normalize_html_anchors) is skipped.
_LEAD_ANCHOR = r"(?:\[\]\{#[^}]*\}\s*)?"
SELF_LABELLED_FIGURE_RE = re.compile(r"^!\[\s*" + _LEAD_ANCHOR + r"[*_]*\s*Fig(?:ure)?\.?\s*\d", re.MULTILINE | re.IGNORECASE)
SELF_LABELLED_TABLE_RE = re.compile(
    r"^(?:Table)?:[ \t]+" + _LEAD_ANCHOR + r"[*_]*\s*Table\s+\d", re.MULTILINE | re.IGNORECASE
)

# Better BibTeX: local endpoint (Zotero desktop) and pandoc filter.
ZOTERO_PROBE_URL = "http://127.0.0.1:23119/better-bibtex/cayw?probe=true"
ZOTERO_LUA_URL = "https://retorque.re/zotero-better-bibtex/exporting/zotero.lua"
CITATION_MODES = ("auto", "zotero", "citeproc", "none")

LEADING_H1_RE = re.compile(r"\A\s*# (.+?)\s*\n")

# `\underline x` / `\overline x` (bare single-token argument, no braces) is
# valid TeX but breaks under unicode-math's redefinition of those commands.
# Brace the argument explicitly -- visually identical, safe under any engine.
BARE_OVER_UNDER_RE = re.compile(r"\\(underline|overline)\s+([A-Za-z])(?![A-Za-z{])")


def extract_leading_h1(text: str) -> tuple[str | None, str]:
    """If `text` starts with a level-1 heading, pull it out as a title."""
    match = LEADING_H1_RE.match(text)
    if not match:
        return None, text
    return match.group(1), text[match.end():]


def brace_bare_over_under(text: str) -> str:
    return BARE_OVER_UNDER_RE.sub(r"\\\1{\2}", text)


MATH_SPAN_RE = re.compile(r"\$\$.+?\$\$|(?<![\\$])\$(?!\s)[^$\n]+?(?<!\s)\$", re.DOTALL)
UNESCAPED_SPECIAL_RE = re.compile(r"(?<!\\)([%#])")


def escape_math_specials(text: str) -> str:
    """Escape `%` and `#` inside math spans.

    Raw `%` starts a TeX comment (swallowing the closing braces, e.g.
    "File ended while scanning use of \\frac") and `#` is a parameter
    character; `\\%` / `\\#` render the literal characters.
    """
    return MATH_SPAN_RE.sub(lambda m: UNESCAPED_SPECIAL_RE.sub(r"\\\1", m.group(0)), text)


SUB_SUP_MACRO_RE = re.compile(r"([_^])(\\[A-Za-z]+)(?=\{)")


def brace_subscript_macro(text: str) -> str:
    """Wrap `_\\mathcal{T}` -> `_{\\mathcal{T}}`.

    A subscript/superscript immediately followed by a macro call (rather
    than `_{...}`) hands that macro's *expansion* to the subscript, which
    trips up unicode-math's handling of commands like \\mathcal in that
    position. Wrapping the whole macro call in braces is visually
    identical and avoids the crash.
    """
    out = []
    i = 0
    for match in SUB_SUP_MACRO_RE.finditer(text):
        start = match.start()
        brace_open = match.end()
        depth = 0
        j = brace_open
        while j < len(text):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        if depth != 0:
            continue  # unbalanced; leave untouched
        out.append(text[i:start])
        out.append(match.group(1) + "{" + match.group(2) + text[brace_open:j + 1] + "}")
        i = j + 1
    out.append(text[i:])
    return "".join(out)


# --- Mermaid ---------------------------------------------------------------
# Pandoc has no Mermaid support, and mermaid-cli (mmdc) needs a modern Node.
# Instead each ```mermaid block is rendered by mermaid.js inside headless
# Chrome, printed to a vector PDF, cropped with pdfcrop, and swapped for an
# image reference before pandoc runs.

MERMAID_VERSION = "11.4.1"
MERMAID_URL = f"https://cdn.jsdelivr.net/npm/mermaid@{MERMAID_VERSION}/dist/mermaid.min.js"
MERMAID_BLOCK_RE = re.compile(
    r"^(?P<fence>`{3,}|~{3,})[ \t]*(?:mermaid|\{[ \t]*\.mermaid(?P<attrs>[^}\n]*)\})[ \t]*\n"
    r"(?P<code>.*?)\n(?P=fence)[ \t]*$",
    re.DOTALL | re.MULTILINE,
)
# Default size on the page: full text width, but never taller than this share
# of the text height (tall TD charts shrink to fit instead of overflowing).
# Override per block: ```{.mermaid width=60%}  or  ```{.mermaid width=9cm height=0.4}
MERMAID_DEFAULT_WIDTH = r"\linewidth"
MERMAID_DEFAULT_MAX_HEIGHT = 0.6
MERMAID_ATTR_RE = re.compile(r"(width|height)\s*=\s*\"?([^\s\"]+)\"?")
CHROME_CANDIDATES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")

MERMAID_HTML = """<!doctype html>
<html><head><meta charset="utf-8">
<style>
  @page {{ size: 4000px 4000px; margin: 0; }}
  html, body {{ margin: 0; padding: 0; background: #ffffff; }}
  body {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; padding: 8px; }}
  pre.mermaid {{ margin: 0; display: inline-block; }}
</style>
<script src="{js}"></script>
</head><body>
<pre class="mermaid">{code}</pre>
<script>
  mermaid.initialize({{ startOnLoad: false, theme: "neutral", securityLevel: "loose",
                        flowchart: {{ htmlLabels: true }} }});
  mermaid.run().then(() => {{ document.title = "done"; }})
               .catch(e => {{ document.body.innerHTML = "<pre>MERMAID ERROR: " + e + "</pre>"; }});
</script>
</body></html>
"""


def find_chrome() -> str | None:
    override = os.environ.get("MD2ALL_CHROME")
    if override:
        return override
    for name in CHROME_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    return None


def mermaid_js_path() -> Path:
    """Local mermaid.min.js: $MD2ALL_MERMAID_JS, else a cached download."""
    override = os.environ.get("MD2ALL_MERMAID_JS")
    if override:
        return Path(override)
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "md2all"
    path = cache / f"mermaid-{MERMAID_VERSION}.min.js"
    if not path.is_file():
        cache.mkdir(parents=True, exist_ok=True)
        print(f"md2all: downloading mermaid {MERMAID_VERSION} (one-time) ...", file=sys.stderr)
        with urllib.request.urlopen(MERMAID_URL, timeout=60) as resp:
            data = resp.read()
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)
    return path


def render_mermaid(code: str, out_pdf: Path, *, chrome: str, js: Path) -> Path:
    """Render one Mermaid diagram to a tightly cropped vector PDF."""
    page = out_pdf.with_suffix(".html")
    page.write_text(MERMAID_HTML.format(js=js.as_uri(), code=html.escape(code)), encoding="utf-8")
    raw = out_pdf.with_name(out_pdf.stem + "_page.pdf")
    subprocess.run(
        [chrome, "--headless", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
         "--allow-file-access-from-files", "--virtual-time-budget=20000",
         f"--print-to-pdf={raw}", page.as_uri()],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
    )
    if not raw.is_file():
        raise RuntimeError(f"Chrome did not write {raw}")
    subprocess.run(["pdfcrop", "--margins", "2", str(raw), str(out_pdf)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_pdf


def _latex_length(value: str, unit: str) -> str:
    """'60%' -> 0.6<unit>, '0.4' -> 0.4<unit>, '9cm' / '\\linewidth' -> as given."""
    if value.endswith("%"):
        return f"{float(value[:-1]) / 100:g}{unit}"
    try:
        return f"{float(value):g}{unit}"
    except ValueError:
        return value


def mermaid_latex(pdf: Path, attrs: str = "") -> str:
    """Raw LaTeX that places a rendered diagram, scaled up or down to fit."""
    opts = dict(MERMAID_ATTR_RE.findall(attrs))
    width = _latex_length(opts.get("width", MERMAID_DEFAULT_WIDTH), r"\linewidth")
    height = _latex_length(opts.get("height", str(MERMAID_DEFAULT_MAX_HEIGHT)), r"\textheight")
    return (
        "\n\\begin{center}\n"
        f"\\includegraphics[width={width},height={height},keepaspectratio]{{{pdf.as_posix()}}}\n"
        "\\end{center}\n"
    )


def mermaid_markdown(pdf: Path, attrs: str = "") -> str:
    """Markdown image of a rendered diagram as PNG (for docx output)."""
    if shutil.which("pdftoppm") is None:
        raise RuntimeError("Mermaid block found but pdftoppm (poppler) is not on PATH")
    png_stem = pdf.with_suffix("")
    subprocess.run(["pdftoppm", "-png", "-r", "200", "-singlefile", str(pdf), str(png_stem)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    width = dict(MERMAID_ATTR_RE.findall(attrs)).get("width", "100%")
    return f"\n![]({png_stem.with_suffix('.png').as_posix()}){{width={width}}}\n"


def replace_mermaid_blocks(text: str, workdir: Path, fmt: str = "pdf") -> str:
    """Swap every ```mermaid fenced block for a rendered image (PDF or PNG)."""
    blocks = list(MERMAID_BLOCK_RE.finditer(text))
    if not blocks:
        return text
    chrome = find_chrome()
    if chrome is None:
        raise RuntimeError("Mermaid block found but no Chrome/Chromium on PATH (set MD2ALL_CHROME)")
    if shutil.which("pdfcrop") is None:
        raise RuntimeError("Mermaid block found but pdfcrop is not on PATH (ships with TeX Live)")
    js = mermaid_js_path()

    def _sub(match: re.Match, counter=iter(range(1, len(blocks) + 1))) -> str:
        code = match.group("code")
        digest = hashlib.sha1(code.encode("utf-8")).hexdigest()[:10]
        pdf = workdir / f"mermaid_{next(counter):02d}_{digest}.pdf"
        render_mermaid(code, pdf, chrome=chrome, js=js)
        attrs = match.group("attrs") or ""
        return mermaid_markdown(pdf, attrs) if fmt == "docx" else mermaid_latex(pdf, attrs)

    return MERMAID_BLOCK_RE.sub(_sub, text)


# Empty HTML anchors used as link targets, e.g. `## 2. Method <a id="sec-method"></a>`.
# pandoc drops raw HTML in LaTeX and docx output, so links to them dangle.
HTML_ANCHOR_RE = re.compile(r"""<a\s+(?:id|name)\s*=\s*["']([^"']+)["']\s*>\s*</a>""")
HEADING_ANCHOR_RE = re.compile(
    r"""^(?P<head>#{1,6}[ \t].*?)[ \t]*<a\s+(?:id|name)\s*=\s*["'](?P<id>[^"']+)["']\s*>\s*</a>[ \t]*$""",
    re.MULTILINE,
)


def normalize_html_anchors(text: str) -> str:
    """Turn empty HTML anchors into pandoc ids so cross-references resolve.

    A trailing anchor on a heading becomes the heading id (`# T {#id}`); any
    other anchor becomes an empty span `[]{#id}` (LaTeX label / docx bookmark).
    Headings that already carry `{...}` attributes keep them; the anchor then
    becomes a span.
    """
    def _heading(match: re.Match) -> str:
        head = match.group("head")
        if head.rstrip().endswith("}"):
            return f"{head} []{{#{match.group('id')}}}"
        return f"{head} {{#{match.group('id')}}}"

    text = HEADING_ANCHOR_RE.sub(_heading, text)
    return HTML_ANCHOR_RE.sub(lambda m: f"[]{{#{m.group(1)}}}", text)


def zotero_running(timeout: float = 2.0) -> bool:
    """True when Zotero desktop with Better BibTeX answers on its local port."""
    try:
        with urllib.request.urlopen(ZOTERO_PROBE_URL, timeout=timeout) as resp:
            return resp.read().decode().strip() == "ready"
    except OSError:
        return False


def zotero_lua_path() -> Path:
    """Local zotero.lua: $MD2ALL_ZOTERO_LUA, else a cached download."""
    override = os.environ.get("MD2ALL_ZOTERO_LUA")
    if override:
        return Path(override)
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "md2all"
    path = cache / "zotero.lua"
    if not path.is_file():
        cache.mkdir(parents=True, exist_ok=True)
        print("md2all: downloading Better BibTeX zotero.lua (one-time) ...", file=sys.stderr)
        with urllib.request.urlopen(ZOTERO_LUA_URL, timeout=60) as resp:
            data = resp.read()
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)
    return path


def resolve_citation_mode(mode: str, fmt: str, cites: bool, probe=zotero_running) -> str:
    """Pick 'zotero', 'citeproc' or 'none'.

    auto: docx that cites something -> zotero if Zotero is running, else
    citeproc with a warning; pdf -> citeproc. zotero: fail if not running.
    """
    if mode not in CITATION_MODES:
        raise RuntimeError(f"unknown citation mode {mode!r} (choose from {CITATION_MODES})")
    if mode == "auto":
        if fmt != "docx" or not cites:
            return "citeproc"
        if probe():
            return "zotero"
        print("md2all: WARNING Zotero with Better BibTeX is not running; citations in the docx "
              "will be plain text that Zotero cannot refresh (start Zotero, or pass "
              "--citations citeproc to silence this).", file=sys.stderr)
        return "citeproc"
    if mode == "zotero" and not probe():
        raise RuntimeError("--citations zotero: Zotero with Better BibTeX is not running")
    return mode


def find_bibliography(input_path: Path, text: str) -> list[Path]:
    """Bibliography next to the input, used only when the text cites something.

    Search order: INPUT.bib, INPUT_References.bib, references.bib, then the
    only .bib file in the folder. Returns [] when nothing matches or when the
    front matter already names a bibliography (pandoc reads that itself).
    """
    if FRONT_MATTER_BIB_RE.search(text) or not CITATION_RE.search(text):
        return []
    folder, stem = input_path.parent, input_path.stem
    for name in (f"{stem}.bib", f"{stem}_References.bib", "references.bib"):
        if (folder / name).is_file():
            return [folder / name]
    candidates = sorted(folder.glob("*.bib"))
    return candidates if len(candidates) == 1 else []


def self_labelled_kinds(text: str) -> set[str]:
    """Float kinds ('figure', 'table') whose captions already carry a number."""
    kinds = set()
    if SELF_LABELLED_FIGURE_RE.search(text):
        kinds.add("figure")
    if SELF_LABELLED_TABLE_RE.search(text):
        kinds.add("table")
    return kinds


def caption_label_header(kinds: set[str]) -> str:
    """LaTeX that drops the automatic "Figure N:" label for self-labelled kinds.

    Only the visible label goes; numbering, \\label and cross-references stay.
    """
    return "".join(
        f"\\captionsetup[{kind}]{{labelformat=empty}}\n" for kind in sorted(kinds)
    )


def build_pandoc_command(
    output_path: Path,
    *,
    title: str | None,
    toc: bool,
    number_sections: bool,
    highlight_style: str,
    margin: str,
    fontsize: str,
    fmt: str = "pdf",
    extra_headers: list[Path] | None = None,
    figure_height: int = DEFAULT_FIGURE_HEIGHT,
    bibliography: list[Path] | None = None,
    csl: Path | None = None,
    citeproc: bool = False,
    zotero_filter: Path | None = None,
) -> list[str]:
    cmd = [
        "pandoc",
        "-f",
        "markdown",
        "-o",
        str(output_path),
        "--standalone",
        "--syntax-highlighting",
        highlight_style,
    ]
    if fmt == "pdf":
        cmd += [
            "--pdf-engine=xelatex",
            "--include-in-header",
            str(PREAMBLE),
        ]
        for header in extra_headers or []:
            cmd += ["--include-in-header", str(header)]
        cmd += [
            "--lua-filter",
            str(FIGURE_HEIGHT_FILTER),
            "-M",
            f"md2all-figure-height={figure_height}%",
            "-V",
            f"geometry:margin={margin}",
            "-V",
            f"fontsize={fontsize}",
            "-V",
            "mainfont=DejaVu Serif",
            "-V",
            "sansfont=DejaVu Sans",
            "-V",
            "monofont=DejaVu Sans Mono",
            "-V",
            "linkcolor=blue",
            "-V",
            "colorlinks=true",
        ]
    if zotero_filter is not None:
        # Live Zotero fields; Word's Zotero "Refresh" formats them.
        cmd += ["--lua-filter", str(zotero_filter)]
    elif citeproc or bibliography:
        cmd.append("--citeproc")
        for bib in bibliography or []:
            cmd += ["--bibliography", str(bib)]
        if csl:
            cmd += ["--csl", str(csl)]
        # Clickable in-text citations that jump to the reference list.
        cmd += ["-M", "link-citations=true"]
    if number_sections:
        cmd.append("--number-sections")
    if toc:
        cmd += ["--toc", "--toc-depth=3"]
    if title:
        cmd += ["-M", f"title={title}"]
    return cmd


def convert(
    input_path: Path,
    output_path: Path | None = None,
    *,
    title: str | None = None,
    keep_h1: bool = False,
    toc: bool = True,
    number_sections: bool = False,
    highlight_style: str = "tango",
    margin: str = "1in",
    fontsize: str = "11pt",
    fmt: str | None = None,
    figure_height: int = DEFAULT_FIGURE_HEIGHT,
    bibliography: list[Path] | None = None,
    csl: Path | None = None,
    citeproc: bool = True,
    citations: str = "auto",
) -> Path:
    if fmt is None:
        suffix = output_path.suffix.lower().lstrip(".") if output_path else ""
        fmt = suffix if suffix in OUTPUT_FORMATS else "pdf"
    if fmt not in OUTPUT_FORMATS:
        raise RuntimeError(f"unsupported output format {fmt!r} (choose from {OUTPUT_FORMATS})")
    if shutil.which("pandoc") is None:
        raise RuntimeError("pandoc not found on PATH")
    if fmt == "pdf" and shutil.which("xelatex") is None:
        raise RuntimeError("xelatex not found on PATH (install a TeX distribution)")

    input_path = input_path.resolve()
    if not input_path.is_file():
        raise FileNotFoundError(input_path)

    output_path = (output_path or input_path.with_suffix(f".{fmt}")).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    text = input_path.read_text(encoding="utf-8")
    resolved_title = title
    body = text
    if not keep_h1:
        extracted_title, remainder = extract_leading_h1(text)
        if extracted_title:
            body = remainder
            resolved_title = resolved_title or extracted_title
    body = normalize_html_anchors(body)
    bibs: list[Path] = []
    use_citeproc = False
    zotero_filter = None
    mode = resolve_citation_mode("none" if not citeproc else citations, fmt,
                                 bool(CITATION_RE.search(text)))
    if mode == "zotero":
        zotero_filter = zotero_lua_path()
        print("md2all: citations as live Zotero fields (press Zotero -> Refresh in Word)",
              file=sys.stderr)
    elif mode == "citeproc":
        bibs = [Path(b).resolve() for b in bibliography or []] or find_bibliography(input_path, text)
        for bib in bibs:
            if not bib.is_file():
                raise FileNotFoundError(bib)
        use_citeproc = bool(bibs) or bool(FRONT_MATTER_BIB_RE.search(text))
        if bibs:
            print(f"md2all: citations from {', '.join(b.name for b in bibs)}", file=sys.stderr)
    if csl is None and use_citeproc:
        csl = DEFAULT_CSL
    if csl is not None:
        csl = Path(csl).resolve()
        if not csl.is_file():
            raise FileNotFoundError(csl)
    with tempfile.TemporaryDirectory(prefix="md2all_") as tmp:
        extra_headers = []
        label_header = caption_label_header(self_labelled_kinds(body))
        if fmt == "pdf" and label_header:
            header = Path(tmp) / "caption_labels.tex"
            header.write_text(label_header, encoding="utf-8")
            extra_headers.append(header)
        cmd = build_pandoc_command(
            output_path,
            title=resolved_title,
            toc=toc,
            number_sections=number_sections,
            highlight_style=highlight_style,
            margin=margin,
            fontsize=fontsize,
            fmt=fmt,
            extra_headers=extra_headers,
            figure_height=figure_height,
            bibliography=bibs,
            csl=csl,
            citeproc=use_citeproc,
            zotero_filter=zotero_filter,
        )
        # Mermaid first, so the TeX fix-ups below never touch diagram source.
        body = replace_mermaid_blocks(body, Path(tmp), fmt=fmt)
        body = brace_bare_over_under(body)
        body = brace_subscript_macro(body)
        body = escape_math_specials(body)
        subprocess.run(cmd, cwd=input_path.parent, input=body, text=True, check=True)
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Markdown file to convert")
    parser.add_argument("-o", "--output", type=Path, default=None, help="Output path (.pdf or .docx)")
    parser.add_argument("--title", default=None, help="Override document title")
    parser.add_argument(
        "--keep-h1",
        action="store_true",
        help="Keep a leading '# Title' line as a numbered section instead of promoting it",
    )
    parser.add_argument("--no-toc", action="store_true", help="Omit table of contents")
    parser.add_argument(
        "--number-sections", action="store_true", help="Let LaTeX auto-number headings"
    )
    parser.add_argument("--highlight-style", default="tango", help="Pandoc code highlight style")
    parser.add_argument("--margin", default="1in", help="Page margin (e.g. 1in, 2.5cm)")
    parser.add_argument("--fontsize", default="11pt", help="Base font size (e.g. 10pt, 11pt, 12pt)")
    parser.add_argument(
        "--to", choices=OUTPUT_FORMATS, default=None,
        help="Output format (default: from -o suffix, else pdf)",
    )
    parser.add_argument(
        "--figure-height", type=int, default=DEFAULT_FIGURE_HEIGHT,
        help="PDF: max image height in percent of the text height (default: %(default)s)",
    )
    parser.add_argument(
        "--bibliography", action="append", type=Path, default=None, metavar="FILE",
        help="Bibliography file (.bib, .json, .yaml); repeatable. Default: found next to INPUT",
    )
    parser.add_argument("--csl", type=Path, default=None, help="Citation style file (.csl); default: Vancouver")
    parser.add_argument("--no-citeproc", action="store_true", help="Leave [@key] citations unresolved")
    parser.add_argument(
        "--citations", choices=CITATION_MODES, default="auto",
        help="auto (default): docx -> live Zotero fields if Zotero+Better BibTeX runs, else citeproc; "
             "pdf -> citeproc",
    )
    args = parser.parse_args(argv)

    try:
        output = convert(
            args.input,
            args.output,
            title=args.title,
            keep_h1=args.keep_h1,
            toc=not args.no_toc,
            number_sections=args.number_sections,
            highlight_style=args.highlight_style,
            margin=args.margin,
            fontsize=args.fontsize,
            fmt=args.to,
            figure_height=args.figure_height,
            bibliography=args.bibliography,
            csl=args.csl,
            citeproc=not args.no_citeproc,
            citations=args.citations,
        )
    except subprocess.CalledProcessError as exc:
        print(f"pandoc failed with exit code {exc.returncode}", file=sys.stderr)
        return exc.returncode
    except (RuntimeError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"wrote {output}")
    return 0


def cli() -> int:
    """Entry point for installed console script."""
    return main()


if __name__ == "__main__":
    raise SystemExit(main())
