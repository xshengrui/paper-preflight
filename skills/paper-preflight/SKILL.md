---
name: paper-preflight
description: Run local paper submission checks on TeX, BibTeX, compiled PDFs and figures before double-blind review or CI. Use for reference replay, anonymity, table arithmetic or print resolution.
---

# Paper Preflight

Use this single instruction file with a shell-enabled Codex, Claude Code, Antigravity or Cursor agent. Ensure the installed command reports version 1.2.0. From a trusted source checkout install with `python -m pip install .` in a dedicated environment.

## Privacy comes first

For any unpublished material, including a cloud-hosted agent working locally, **always use --summary-only**. Keep paths neutral, with shell variables set locally. Never paste manuscript data, inspect detailed reports, fetch URLs, use --online, or enable title lookup on a draft. Never send output to another service. Summary mode reduces output, it does not secure shell history, filenames, tool permissions or the agent itself. For private names use a fully local shell outside the agent.

## Route

- `paper-preflight check "$PAPER" --summary-only --strict` routes all supported files. Default offline. Add a trusted local --offline-fixture for registry replay.
- `paper-preflight cite "$BIB" --summary-only --strict` screens identifiers. No snapshot means unverified for unknown records. Only after explicit permission for public data can --online send identifiers. A second opt-in --enable-title-lookup sends titles and years for records without identifiers. The flag alone stays offline.
- `paper-preflight blind "$PAPER" --summary-only --strict` flags identity markers. Public repository links warn by default. Exact URL allowlist files are local. Denied owners override allowed links even inside inline code. Check workshop and track suffixes in both `\documentclass` and `\usepackage`. Treat BLIND.XMP_XML, BLIND.PDF_COMPRESSED and FIG.PDF_COMPRESSED as gaps that require local inspection. Only dictionary members of single-filter FlateDecode `/ObjStm` without DecodeParms are supported. The 4 MiB decoded budget is shared with XMP. Encrypted streams and multiple filters are skipped.
- `paper-preflight tables "$TEX" --summary-only --strict` checks flat data under a simple header or grouped `\multicolumn` and `\multirow` headers with a flat subheader before `\midrule`. Merged data blocks skip. Supply direction by 1-based column only when the author confirms it.
- `paper-preflight figs "$FIGURES" --column-width-in 3.3 --min-dpi 300 --summary-only --strict` measures bitmaps, inspects SVG links and checks visible PDF resources.

Repeat `--deny-handle` for an owner or profile ID, `--deny-name` for a literal name, and use `--allowlist FILE` for exact public URLs. Keep private selectors outside agent sessions. Use `--higher-is-better COLUMN` or `--lower-is-better COLUMN` for confirmed directions. Each accepts a header, one-based index or quoted wildcard and may be repeated.

Use --format json for automation. Use a fresh --out path only when requested, with an existing parent outside the scanned tree. Even --force cannot create a report inside that tree through a symlink. Never overwrite user files without approval. Use `--format md` for a Markdown table. `--out` defaults to text for check, blind, tables and figs, and JSON for cite. With `--quiet` (`-q`) the terminal prints one line of counts but saved files retain detail unless `--summary-only` is also present. Quiet mode keeps error details on stderr. Only `--summary-only` redacts errors. **Cloud agents must never open or read detailed reports.** If details are needed, ask the user to rerun the command privately in a local terminal. Never request that they paste the details back.

Directory scans skip template packages and continue past an unreadable file with INPUT.FILE. Report these gaps. An explicit bad file exits 2. BLIND.PDF_REVISIONS means older content may remain. Inspect all flagged versions locally. Check final submission switches including EMNLP, NAACL and ICLR. FIG.PDF_TYPE3_FONT counts visible Type 3 fonts once per PDF. Check venue requirements before changing font settings. Tables support bounded repeated columns and flat tabular*, tabularx and tabulary layouts.

For the included public regression case run from the repository root. It intentionally exits 1.

```sh
paper-preflight cite --summary-only --strict --offline-fixture examples/benchmark_30.json --enable-title-lookup examples/benchmark_30.bib
```

## Citation replay and network failures

Use `paper-preflight cite --summary-only --strict --offline-fixture snapshot.json references.bib` to replay a trusted local registry snapshot. Use `paper-preflight check paper/ --summary-only --offline-fixture snapshot.json` for a directory. Missing records stay unverified. Replay never falls back to live requests. In `cite --summary-only`, the status codes are the only rule codes. Only their counts appear on screen and in saved reports. No titles, authors, citation keys or identifiers are returned.

Only explicit permission for public data allows `check --online` or `cite --online`. Title search still requires separate consent. HTTP 429 and timeout failures use bounded backoff, up to three attempts per request. A Retry-After delay above 30 seconds or a final 429 pauses the source for this run. Unresolved requests become `unverified`. Stop live attempts and use a trusted offline snapshot when available. Never infer a missing publication from a network error.

## Interpret and stop

Exit 2 means input or argument error, so stop and request corrected inputs. With --strict, exit 1 means FAIL or, in standalone cite, any status outside review. Exit 0 means execution succeeded and no active gate blocked. Without --strict, findings still exit 0. Report counts, rule codes and coverage gaps. Never equate SKIP with PASS. A review record needs original-source verification. Do not change manuscripts, bibliography entries, font embedding, or table rankings automatically. No TeX execution, PDF rendering, proof of anonymity, or scientific validation.
