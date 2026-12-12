"""Tests for md2all conversion functions."""
import pytest
from pathlib import Path
from md2all.convert import (
    extract_leading_h1,
    brace_bare_over_under,
    brace_subscript_macro,
)


class TestExtractLeadingH1:
    """Test leading H1 extraction."""

    def test_extract_title(self):
        """Extract title from leading H1."""
        text = "# My Document\n\nSome content here."
        title, body = extract_leading_h1(text)
        assert title == "My Document"
        assert body == "\nSome content here."

    def test_no_title(self):
        """Return None if no leading H1."""
        text = "Some content without heading."
        title, body = extract_leading_h1(text)
        assert title is None
        assert body == text

    def test_whitespace_handling(self):
        """Handle whitespace around H1."""
        text = "# Title with spaces  \n\nBody text"
        title, body = extract_leading_h1(text)
        assert title == "Title with spaces"
        assert body == "\nBody text"


class TestBraceBareMacros:
    """Test bracing of bare \\underline and \\overline."""

    def test_underline_single_char(self):
        """Brace bare underline."""
        text = r"This is \underline x important."
        result = brace_bare_over_under(text)
        assert result == r"This is \underline{x} important."

    def test_overline_single_char(self):
        """Brace bare overline."""
        text = r"This is \overline y important."
        result = brace_bare_over_under(text)
        assert result == r"This is \overline{y} important."

    def test_already_braced(self):
        """Leave already-braced macros unchanged."""
        text = r"This is \underline{abc} unchanged."
        result = brace_bare_over_under(text)
        assert result == text

    def test_multiple_macros(self):
        """Handle multiple macros in one string."""
        text = r"\underline x and \overline y"
        result = brace_bare_over_under(text)
        assert result == r"\underline{x} and \overline{y}"


class TestBraceSubscriptMacro:
    """Test bracing of subscripts followed by macros."""

    def test_subscript_with_macro(self):
        """Brace subscript macro like _\\mathcal{T}."""
        text = r"Let $_\mathcal{T}$ be the set."
        result = brace_subscript_macro(text)
        assert result == r"Let $_{\\mathcal{T}}$ be the set."

    def test_no_subscript_macro(self):
        """Leave normal subscripts alone."""
        text = r"Let $a_i$ be the index."
        result = brace_subscript_macro(text)
        assert result == text

    def test_superscript_with_macro(self):
        """Handle superscript macros."""
        text = r"Power: $x^\mathbf{n}$ here."
        result = brace_subscript_macro(text)
        assert result == r"Power: $x^{\mathbf{n}}$ here."


class TestMermaidBlocks:
    """Test detection and replacement of ```mermaid fenced blocks."""

    def test_detects_backtick_and_tilde_fences(self):
        from md2all.convert import MERMAID_BLOCK_RE

        text = "a\n```mermaid\nflowchart LR\n  A --> B\n```\nb\n~~~{.mermaid}\ngraph TD\n~~~\n"
        codes = [m.group("code") for m in MERMAID_BLOCK_RE.finditer(text)]
        assert codes == ["flowchart LR\n  A --> B", "graph TD"]

    def test_ignores_other_code_blocks(self):
        from md2all.convert import MERMAID_BLOCK_RE

        assert not MERMAID_BLOCK_RE.search("```python\nprint(1)\n```\n")

    def test_no_blocks_is_noop(self, tmp_path):
        from md2all.convert import replace_mermaid_blocks

        text = "plain text\n```python\nx = 1\n```\n"
        assert replace_mermaid_blocks(text, tmp_path) == text

    def test_block_replaced_by_image(self, tmp_path, monkeypatch):
        import md2all.convert as c

        calls = []
        monkeypatch.setattr(c, "find_chrome", lambda: "chrome")
        monkeypatch.setattr(c.shutil, "which", lambda name: "/bin/" + name)
        monkeypatch.setattr(c, "mermaid_js_path", lambda: tmp_path / "m.js")
        monkeypatch.setattr(c, "render_mermaid", lambda code, pdf, **kw: calls.append(code) or pdf)
        out = c.replace_mermaid_blocks("x\n```mermaid\nclassDef a fill:#fff\n```\ny\n", tmp_path)
        assert calls == ["classDef a fill:#fff"]
        assert "```" not in out and "\\includegraphics" in out and ".pdf}" in out

    def test_default_size_fills_width_with_height_cap(self, tmp_path):
        from md2all.convert import mermaid_latex

        tex = mermaid_latex(tmp_path / "d.pdf")
        assert r"width=\linewidth,height=0.6\textheight,keepaspectratio" in tex

    def test_size_attributes(self, tmp_path):
        from md2all.convert import MERMAID_BLOCK_RE, mermaid_latex

        m = MERMAID_BLOCK_RE.search("```{.mermaid width=60% height=0.3}\ngraph LR\n```\n")
        tex = mermaid_latex(tmp_path / "d.pdf", m.group("attrs"))
        assert r"width=0.6\linewidth,height=0.3\textheight" in tex
        assert r"width=9cm" in mermaid_latex(tmp_path / "d.pdf", "width=9cm")


class TestNormalizeHtmlAnchors:
    """Empty HTML anchors become pandoc ids so cross-references resolve."""

    def test_heading_anchor_becomes_heading_id(self):
        from md2all.convert import normalize_html_anchors
        text = '## 5.4 Capacity factors <a id="sec-cf"></a>\n'
        assert normalize_html_anchors(text) == "## 5.4 Capacity factors {#sec-cf}\n"

    def test_inline_anchor_becomes_empty_span(self):
        from md2all.convert import normalize_html_anchors
        text = ': Table 4. Classes kept. <a id="tbl-clc"></a>\n'
        assert normalize_html_anchors(text) == ": Table 4. Classes kept. []{#tbl-clc}\n"

    def test_heading_with_attributes_keeps_them(self):
        from md2all.convert import normalize_html_anchors
        text = '# Intro {.unnumbered} <a id="sec-intro"></a>\n'
        assert normalize_html_anchors(text) == "# Intro {.unnumbered} []{#sec-intro}\n"

    def test_text_without_anchors_unchanged(self):
        from md2all.convert import normalize_html_anchors
        text = 'See <a href="https://x.org">x</a>.\n'
        assert normalize_html_anchors(text) == text


class TestSelfLabelledCaptions:
    """Captions that carry their own number switch off LaTeX's auto label."""

    def test_detects_bold_figure_with_leading_anchor(self):
        from md2all.convert import self_labelled_kinds
        text = "![[]{#fig-a}**Figure 1. Map.**](a.png)\n"
        assert self_labelled_kinds(text) == {"figure"}

    def test_detects_both_table_caption_syntaxes(self):
        from md2all.convert import self_labelled_kinds
        assert self_labelled_kinds(": Table 2. Costs.\n") == {"table"}
        assert self_labelled_kinds("Table: **Table 2.** Costs.\n") == {"table"}

    def test_plain_captions_keep_auto_labels(self):
        from md2all.convert import self_labelled_kinds
        assert self_labelled_kinds("![A map of sites](a.png)\n: Costs by year.\n") == set()

    def test_header_only_for_detected_kinds(self):
        from md2all.convert import caption_label_header
        assert caption_label_header({"figure"}) == "\\captionsetup[figure]{labelformat=empty}\n"
        assert caption_label_header(set()) == ""


class TestOutputFormat:
    """Format follows --to, else the output suffix, else pdf."""

    def test_docx_command_has_no_latex_options(self):
        from md2all.convert import build_pandoc_command
        cmd = build_pandoc_command(
            Path("out.docx"), title=None, toc=False, number_sections=False,
            highlight_style="tango", margin="1in", fontsize="11pt", fmt="docx",
        )
        assert "--pdf-engine=xelatex" not in cmd
        assert not any("geometry" in part for part in cmd)

    def test_pdf_command_caps_figure_height(self):
        from md2all.convert import build_pandoc_command
        cmd = build_pandoc_command(
            Path("out.pdf"), title=None, toc=False, number_sections=False,
            highlight_style="tango", margin="1in", fontsize="11pt", figure_height=55,
        )
        assert "md2all-figure-height=55%" in cmd


class TestCitations:
    """Bibliography discovery and citeproc options."""

    def test_finds_references_bib_next_to_input(self, tmp_path):
        from md2all.convert import find_bibliography
        md = tmp_path / "paper.md"
        bib = tmp_path / "paper_References.bib"
        bib.write_text("@misc{a, title={A}}\n")
        assert find_bibliography(md, "As shown [@a].\n") == [bib]

    def test_no_bib_when_nothing_is_cited(self, tmp_path):
        from md2all.convert import find_bibliography
        (tmp_path / "paper.bib").write_text("@misc{a, title={A}}\n")
        text = "Mail me at someone@example.org.\n"
        assert find_bibliography(tmp_path / "paper.md", text) == []

    def test_front_matter_bibliography_left_to_pandoc(self, tmp_path):
        from md2all.convert import find_bibliography
        (tmp_path / "paper.bib").write_text("@misc{a, title={A}}\n")
        text = "---\ntitle: T\nbibliography: other.bib\n---\n\nSee [@a].\n"
        assert find_bibliography(tmp_path / "paper.md", text) == []

    def test_ambiguous_folder_finds_nothing(self, tmp_path):
        from md2all.convert import find_bibliography
        (tmp_path / "one.bib").write_text("")
        (tmp_path / "two.bib").write_text("")
        assert find_bibliography(tmp_path / "paper.md", "See [@a].\n") == []

    def test_command_has_citeproc_bib_and_csl(self):
        from md2all.convert import build_pandoc_command, DEFAULT_CSL
        cmd = build_pandoc_command(
            Path("out.docx"), title=None, toc=False, number_sections=False,
            highlight_style="tango", margin="1in", fontsize="11pt", fmt="docx",
            bibliography=[Path("refs.bib")], csl=DEFAULT_CSL, citeproc=True,
        )
        assert "--citeproc" in cmd
        assert cmd[cmd.index("--bibliography") + 1] == "refs.bib"
        assert cmd[cmd.index("--csl") + 1].endswith("vancouver.csl")

    def test_default_style_is_bundled_vancouver(self):
        from md2all.convert import DEFAULT_CSL
        assert DEFAULT_CSL.is_file()
        assert "Vancouver" in DEFAULT_CSL.read_text(encoding="utf-8")


class TestCitationMode:
    """Zotero live fields for docx when Zotero runs; citeproc otherwise."""

    def test_docx_uses_zotero_when_running(self):
        from md2all.convert import resolve_citation_mode
        assert resolve_citation_mode("auto", "docx", True, probe=lambda: True) == "zotero"

    def test_docx_falls_back_with_warning(self, capsys):
        from md2all.convert import resolve_citation_mode
        assert resolve_citation_mode("auto", "docx", True, probe=lambda: False) == "citeproc"
        assert "WARNING" in capsys.readouterr().err

    def test_pdf_always_citeproc(self):
        from md2all.convert import resolve_citation_mode
        assert resolve_citation_mode("auto", "pdf", True, probe=lambda: True) == "citeproc"

    def test_forced_zotero_fails_loudly(self):
        from md2all.convert import resolve_citation_mode
        with pytest.raises(RuntimeError):
            resolve_citation_mode("zotero", "docx", True, probe=lambda: False)

    def test_zotero_command_uses_filter_not_citeproc(self, tmp_path):
        from md2all.convert import build_pandoc_command
        cmd = build_pandoc_command(tmp_path / "o.docx", title=None, toc=False, number_sections=False,
                                   highlight_style="tango", margin="1in", fontsize="11pt", fmt="docx",
                                   bibliography=[tmp_path / "r.bib"], zotero_filter=tmp_path / "zotero.lua")
        assert "--lua-filter" in cmd and "--citeproc" not in cmd
