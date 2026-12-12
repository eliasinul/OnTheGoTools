# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased] - 2026-12-12

### Added
- `--citations auto|zotero|citeproc|none` (default `auto`). For docx, `[@key]`
  citations become live Zotero fields through Better BibTeX's pandoc filter
  `zotero.lua` when Zotero desktop with Better BibTeX is running; press
  Zotero -> Refresh in Word. Otherwise md2all warns and uses citeproc.
  PDF output keeps citeproc. Keys must be pinned Better BibTeX keys.
  Filter is cached in ~/.cache/md2all (override `$MD2ALL_ZOTERO_LUA`).

## [0.2.0] - 2026-12-10

### Changed
- Renamed the tool from `md2pdf` to `md2all` (folder, package, CLI). The
  `md2pdf` command remains as an alias. Environment variables are now
  `MD2ALL_CHROME` and `MD2ALL_MERMAID_JS`.

### Added
- Word output: `-o OUT.docx` or `--to docx`. Mermaid diagrams become PNG.
- Empty HTML anchors (`<a id="sec-x"></a>`) are converted to pandoc ids, so
  cross-references resolve in PDF and docx.
- Captions that already start with "Figure N" / "Table N" switch off the
  automatic LaTeX label, avoiding "Figure 1: Figure 1. ...".
- `--figure-height` (default 60 % of text height) caps images so figure and
  caption fit on one page; figure captions are set in a smaller font.

- Citations: `[@key]` resolved with citeproc from `--bibliography FILE`, a
  front-matter `bibliography:`, or a .bib next to the input (INPUT.bib,
  INPUT_References.bib, references.bib, or the only .bib in the folder).
  Default style is Vancouver (NLM citation-sequence, `assets/vancouver.csl`,
  CC BY-SA 3.0, from zotero.org/styles/vancouver); override with `--csl`,
  disable with `--no-citeproc`. Same style in PDF and docx.

### Fixed
- Builds with pandoc 3.13: deferred `\hypersetup`, `--syntax-highlighting`,
  and an ignored `alt` key for graphicx versions before 2024.
- Documents with a `subtitle:` no longer loop ("TeX capacity exceeded").

## [0.1.0] - 2025-11-22

### Added
- Initial release of `md2pdf`
- Markdown to PDF conversion via pandoc + xelatex
- Print-ready styling with consistent fonts and layout
- Automatic title page extraction from leading `# Title` heading
- Table of contents generation (can be disabled)
- Code syntax highlighting with customizable themes
- TeX compatibility fixes for unicode-math
- Configurable margins, font sizes, and styling
- Command-line interface with `md2pdf` command
- Programmatic API via `convert()` function
- Comprehensive test suite
- Automated setup script for dependency installation
- Full documentation in README, DEVELOPMENT, and ARCHITECTURE guides

### Technical Details
- Python 3.9+ support
- Zero Python package dependencies
- External dependencies: pandoc, xelatex, DejaVu fonts

## Planned Features

- Journal-specific style profiles
- DOCX export support
- Custom template support
- Bibliography/citation integration
