# Paper Preflight

[![CI](https://github.com/xshengrui/paper-preflight/actions/workflows/ci.yml/badge.svg)](https://github.com/xshengrui/paper-preflight/actions/workflows/ci.yml)

**Catch AI-Hallucinated Citations** · Find double-blind leaks · Recheck LaTeX averages and bold scores · Check figure DPI and Type 3 fonts

Run `paper-preflight check paper/ --strict --summary-only` before each submission. Your draft stays local by default. CI gets a repeatable exit code and a count of skipped checks.

| Why download it? | A prompt needs | Paper Preflight checks |
|---|---|---|
| **Catch AI-Hallucinated Citations** | A reference and a trusted record | Malformed DOIs, Crossref 404s, and title, first-author, year or conference edition mismatches such as `CVPR '15` vs `CVPR '16`. Optional OpenAlex title lookup. |
| **Protect double-blind review** | Manuscript excerpts and metadata | Author names in TeX, PDF metadata and embedded figures, plus camera-ready switches |
| **Verify LaTeX tables** | Cells and ranking conventions | Displayed means, bold winners and underlined runners-up when the ranking direction is clear |
| **Check figures** | Pixel dimensions, print size and font data | Effective DPI at the target width and Type 3 fonts in PDFs |

**Citation privacy.** Offline, `cite` checks identifier syntax and can replay a saved snapshot. Only use `cite --online` with public references to query Crossref or arXiv. Add `--enable-title-lookup` to send a title and year to OpenAlex when identifiers are missing. A 404 or mismatch warrants review. It cannot prove fabrication or AI authorship.

[中文说明](README_CN.md) · Python 3.9+ · MIT · No runtime dependencies

## What the public papers revealed

- **[LoRA PDF](https://arxiv.org/pdf/2106.09685v2)** — An embedded figure retained an author name in `/PTEX.InfoDict`. In the [source](https://arxiv.org/src/2106.09685v2), `expt.tex:188` flagged **91.6** below **91.7**, both bold in one column.
- **[DoRA source](https://arxiv.org/src/2402.09353v6)** — Two LLaVA means differed from the displayed scores. Recomputed **66.9857** and **67.7**, printed **66.9** and **67.6**. Check rounding before editing.
- **[Five arXiv PDFs](AUDIT_PREP.md)** — Python’s standard library decoded **74 `/ObjStm` streams**. Type 3 warnings are grouped per PDF and suggest `pdf.fonttype=42` for Matplotlib.

![Project files flow through blind, tables, figs and cite into one local report](assets/architecture.png)

## First run

Install directly from GitHub with Git and pip.

```sh
pip install "git+https://github.com/xshengrui/paper-preflight.git"
```

From an extracted source archive, in a virtual environment, run the following commands. The first two checks pass. The last one deliberately finds a low-resolution JPEG and other seeded problems.

```sh
python -m pip install .
paper-preflight --version
python -m paper_preflight figs benchmark/plot.png --strict
paper-preflight cite benchmark/dora.bib --offline-fixture benchmark/dora.json --strict
paper-preflight check benchmark --offline-fixture benchmark/dora.json --strict --summary-only
```

Expected summary: **27 PASS, 8 FAIL, 4 WARN, 12 SKIP**, exit 1. These count findings, including successful measurements. To install without network or build tooling, use `python -m pip install --no-index dist/paper_preflight-1.2.0-py3-none-any.whl` from the release directory. The wheel includes the CLI, skill, both READMEs and architecture diagram. The source archive also includes the fixtures. Building from source may download setuptools.

## Quickstart for pull requests

Keep the verified wheel in `tools/` and submission files in `paper/`. Save this workflow as `.github/workflows/preflight.yml` in the manuscript repository. Use a runner authorized to access the draft. The summary limits log content, while checkout still gives the runner access to files.

```yaml
name: Paper preflight
on: [pull_request]
permissions: {contents: read}
jobs:
  manuscript:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: python3 -m venv .pp && .pp/bin/python -m pip install --no-index tools/paper_preflight-1.2.0-py3-none-any.whl
      - run: .pp/bin/paper-preflight check paper/ --strict --summary-only
```

## Terminal preview

These are filtered local runs on the public [LoRA PDF](https://arxiv.org/pdf/2106.09685v2), [DoRA source](https://arxiv.org/src/2402.09353v6) and [DoRA PDF](https://arxiv.org/pdf/2402.09353v6), named as shown below. The distribution only includes smaller regression fixtures. In CI, run the unfiltered command above to preserve the exit code.

```console
$ paper-preflight blind lora.pdf | grep -F 'BLIND.PDF_AUTHOR'
FAIL BLIND.PDF_AUTHOR lora.pdf — Non-anonymous PDF author (embedded /PTEX.InfoDict object 194 0, Author)
$ paper-preflight tables dora/paper.tex | grep -F 'TABLE.AVG'
PASS TABLE.AVG paper.tex:531 — Last column mean 66.5143, printed 66.5
FAIL TABLE.AVG paper.tex:532 — Last column mean 66.9857, printed 66.9
FAIL TABLE.AVG paper.tex:533 — Last column mean 67.7, printed 67.6
$ paper-preflight figs dora.pdf | grep -F 'FIG.PDF_TYPE3_FONT'
WARN FIG.PDF_TYPE3_FONT dora.pdf — 10 visible Type 3 font objects. Check venue requirements for bitmap glyphs. In Matplotlib set pdf.fonttype=42 and ps.fonttype=42.
```

## Before submission

```sh
paper-preflight check paper/ --strict --summary-only --format json --out counts.json
paper-preflight blind paper/ --deny-handle example-lab --allowlist public-urls.txt
paper-preflight tables paper/results.tex --higher-is-better 2 --lower-is-better Latency
paper-preflight figs paper/figures --column-width-in 6.8 --min-dpi 300
paper-preflight cite references.bib --offline-fixture snapshot.json --format md --quiet --out review.md
```

| Command | Gate with `--strict` | Default `--out` format |
|---|---|---|
| `check`, `blind`, `tables`, `figs` | Exit 1 on FAIL. For citations only invalid and mismatch block. | Text |
| `cite` | Exit 1 for any status other than review, including unverified. | JSON |

Use `--format md` for a findings table or `--format json` for structured data. By default the terminal also shows results. **`--quiet` / `-q`** prints one line of counts and leaves saved detail intact. Errors still explain the cause on stderr. **`--summary-only`** redacts both destinations. Combine them to save only summary data with minimal terminal output.

Keep reports outside the scanned tree. All commands accept `--summary-only`, `--strict`, `--format json|md` and `--out`. Output names must be new unless you specify `--force`. Even with `--force`, input aliases and linked files stay protected. Directory scans reject new and existing report paths inside the scanned tree, including paths reached through a symlink. Choose an existing parent directory outside it. Normal reports may contain manuscript details. With **--summary-only**, terminal and saved reports contain only counts and rule codes. Input errors become generic. Shell history, arguments and external agent permissions remain under your control.

| Exit | Meaning |
|---|---|
| 0 | Completed. No active gate blocked. Without strict mode even findings return 0. |
| 1 | Strict mode found FAIL. Standalone cite retains a stricter contract and requires every record to reach review. |
| 2 | Bad flags, no applicable inputs, empty or invalid individual input, or unavailable report destination. |

In directory mode a damaged, empty or non-UTF-8 file yields an `INPUT.FILE` SKIP with a location and reason. Other files still run. Passing that bad file directly exits 2. Directory scans omit `.sty`, `.cls` and `.bst` templates. Pass one explicitly to inspect it.

**WARN** requests inspection. **SKIP** identifies missing coverage. Always review both. A successful run cannot certify anonymity or scientific validity.

## Rules and routing

- **check** walks supported files in stable order. Hidden entries, linked children and common build or environment directories are excluded. It screens project text including Markdown, TOML, README and setup.py, sends TeX to tables, BibTeX to cite, and PDFs to both blind and figs. A single TXT or TSV can also be a reference list. It never runs project code or TeX.
- **blind** strips unescaped TeX comments and flags author and thanks fields, acknowledgments, funding markers, emails, home paths, unresolved references and draft markers. Anonymous placeholders are allowed. GitHub, GitLab, Bitbucket, GitHub/GitLab Pages, Hugging Face, ORCID, Google Scholar and OpenReview profile links warn. Deny a handle by its owner path or profile ID. Final and accepted switches block in `\usepackage` and `\documentclass` for recognized venues such as EMNLP, NAACL, ICLR and ACL. A four-digit year can be followed by one workshop or track suffix, as in `neurips_2025_ml4ps`. NeurIPS preprint mode also blocks. Other recognized venue preprint options warn. Percent comments apply only to TeX and BibTeX sources. Inline verb and lstinline literals suppress unresolved-reference markers. Put one exact public URL per line in the allowlist. Repeat `--deny-handle` for repository owners and `--deny-name` for literal names. Denials override the allowlist even inside Markdown backticks, `\verb`, `\url` and `\href`.
- **tables** separates blocks at `\midrule`. A row with the wrong width blocks, mixed decimal precision warns. Directions come from ↑, ↓, their TeX equivalents, Acc, F1, BLEU, ROUGE, PSNR, Loss, PPL, MSE, MAE, Error or Latency. Override by header or 1-based position, or quote `'*'` for all numeric columns. Bold means best and underline means second. Missing emphasis is allowed. Avg, Average and Mean trigger arithmetic on displayed central values, including cells with ± and percent signs. The tolerance is half a unit of the reported last place.
- **figs** divides width in pixels by inches. The default is 3.3 inches and 300 DPI. For example, 1200 px yields 363.64 DPI even when tagged 72. SVG raster links warn. Visible PDF images get a full-page estimate, and font descriptors without a font file key warn.
- **cite** incorporates Research Cite Guard 2.0.2. Accepts BibTeX, TSV or one reference per line, plus stdin via `-`. BibTeX permits `%` and `#` comment lines and ordinary introductory text. Export banners from Zotero, JabRef and Mendeley may include dates. Citation-like prose, identifiers or stray keys between entries may trigger a mixed-format error with a line number. Separate mixed formats. Use `--input-format` to select a parser, `-j` and `-m` to save both detailed formats. The default is offline. Without a fixture the tool can still flag unsafe or malformed identifiers. For public data only, `--online` on check or cite enables Crossref DOI and arXiv ID requests. Adding `--enable-title-lookup` permits OpenAlex title and year searches when identifiers are absent. The latter flag alone only affects replay. Optional Crossref contact via `--mailto` is transmitted online. Never use online mode for an unpublished draft.

| cite status | check result | Next action |
|---|---|---|
| review | PASS | Verify the claim against the source table, conditions and denominator. |
| invalid | FAIL | Inspect syntax, registry and version. A Crossref 404 cannot establish nonexistence. |
| mismatch | FAIL | Compare author, year, title and venue with the record. |
| ambiguous | WARN | Select the correct candidate manually. |
| unverified | SKIP | Supply evidence or retry later. Older snapshots called this pending. |

## Limitations

- TeX analysis uses patterns. Macro-generated identities, verbatim text, conditional compilation, split markers and style definitions may escape or confuse checks. Funding language or unfinished references in examples can trigger findings. PDF checks inspect Author, Creator and Producer strings across visible object dictionaries and plain or single-filter FlateDecode XMP. The XML parser matches namespace URIs and reads CDATA and UTF-16 packets. PDF 1.5+ `/ObjStm` support follows [ISO 32000-1 §7.5.7](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf#page=54) for single-layer `/FlateDecode` without `/DecodeParms`. Only dictionary members are extracted. Direct /N and /First and a valid integer index are required. The limit is 10,000 members per stream. Object streams and XMP share a 4 MiB decoded budget per file, with object streams processed first. A zlib error closes the remaining budget. Encryption, multiple filters, bad indexes and budget exhaustion produce a PDF_COMPRESSED skip for object streams. Unsupported filters, encryption, malformed XMP and size limits produce SKIP. Known PDF tool URLs do not trigger repository warnings. Explicit denials still apply. Repeated PDF objects trigger a revision SKIP. Anonymity checks inspect every visible version, while figures use the last visible version of each object. The scanner does not reconstruct the active cross-reference table. The PDF scanner handles nested and escaped literals and hex strings. When a direct stream length is unavailable, it looks for an endstream/endobj pair. It cannot reconstruct arbitrary damaged PDFs. Creator names use a software list and name pattern. Ambiguous tools may need manual review. No OCR, identity inference or inspection of rendered page text.
- The `tabular`, `tabular*`, `tabularx` and `tabulary` environments need a leading row label and flat observations. A grouped `\multicolumn` or `\multirow` header must end in one flat row before `\midrule`. Empty sublabels can inherit a single-column parent. Group titles do not set metric direction. `\cmidrule` and `\cline` mark visual separators. Supported columns include l/c/r, p/m/b, S, X and L/C/R/J. Width and spacing arguments are skipped. Repeats such as `*{3}{c}` are counted without expansion, up to 100 copies per repeat, eight nesting levels and 1,024 total columns. Common bold commands, underline, uline, signed values, stars and daggers are supported. Merged data cells, custom commands and unclear headers can skip a block or whole table. Unknown directions and tied runner-up ranks skip that comparison. A single summary row after a midrule can use the sole preceding data block. Multiple candidate blocks cause SKIP. A final Avg., Average or Mean skips explicitly labeled Params columns and treats the remaining intermediate columns as comparable scores. Remove any other unrelated numbers first. Weighted averages, extra hidden precision and custom emphasis conventions can legitimately disagree.
- PNG IHDR/pHYs and JPEG SOF0/SOF2/JFIF are header measurements. Pixel quality, rotation, full decode and file integrity are outside scope. SVG checks inspect image references without fetching them. PDF resources may be unused. Image DPI assumes the image fills a single direct MediaBox. Actual placement, masks, CTM transforms, font sizes, glyph outlines, embedding completeness and white margins are outside scope.
- Registry services change. Missing fields, alternate dates, abbreviated names and incomplete venue lists need manual review. arXiv checks use first posting year and omit venue. A snapshot is only as trustworthy and current as its provenance.

## Reproduce and integrate

Run `python -m unittest discover -v` and `python benchmark/replay.py`. The [benchmark notes](benchmark/README.md) explain a displayed-average discrepancy in [DoRA Table 1](https://arxiv.org/html/2402.09353v6) and the 42-reference replay. The optional artwork generator uses Pillow outside the installed package.

Use [the single agent skill](skills/paper-preflight/SKILL.md) in a shell-capable Codex, Claude Code, Antigravity or Cursor environment. Install the directory in a supported skill location or load the instructions manually. Never give a hosted agent access to private reports.
