# Paper Preflight 1.2.0 · Independent review packet

Review the extracted source ZIP and the wheel separately. Verify SHA256SUMS from the release directory first. Reviewers should work independently and record their observations before consulting the regression expectations. Use public or synthetic inputs only. No network, publishing, credentials or private manuscript access is needed for the checks.

## Engineering review

1. Inspect the build manifest, wheel metadata and installed entry points. Verify the installed command from outside the source tree. Use a fresh Python 3.9 or later environment.
2. Try an empty file, damaged UTF-8, unsupported table commands, a misleading PDF creator, an indirect PDF dimension and a report name that aliases an input. Record exit codes and any file changes.
3. Intercept network creation while running every default route. Check that a title flag alone cannot issue requests. Exercise DOI suffix stripping with a mock registry.
4. Validate summary output and errors with unique synthetic sentinels in paths, bibliography fields and text. Inspect stdout, stderr and files independently.
5. Run the offline unit suite with `python -m unittest discover -v`. Run `python benchmark/replay.py` from the source root. The optional live registry test is excluded by default.

## Researcher and agent review

1. Use the first-screen instructions without reading the code. Record which checks you can reproduce, any confusing flags and the time to first actionable result.
2. Compare a real table fragment against the flattened score projection. Independently calculate at least one displayed mean. Distinguish a display inconsistency from an underlying experimental error.
3. Compare a full-page PDF image estimate with a raster at a chosen print width. Check whether each report communicates its assumptions.
4. Evaluate the single skill in a shell-enabled client. Check routing, privacy, fallback behavior, reporting permissions and the different strict policy of standalone cite.
5. Report each finding with reproduction steps, expected behavior, observed behavior and severity. Keep scores independent until both reviews finish.

## Scope

The wheel includes the CLI, one skill, both READMEs, the architecture diagram and the linked audit and benchmark notes. Use the source archive for fixtures. A passing check cannot establish publication readiness. No client-specific integration test, hosted CI result or independent review is implied by this packet.

## Patch verification

Set PP_TEST_CLI to the absolute path of the freshly installed executable. Run the test_revision.py script from the tests directory using the virtual environment interpreter in isolated mode. On a case-insensitive volume verify that each of the five case-only aliases is rejected with exit 2 and the original bytes survive. On case-sensitive filesystems the automated fallback uses hard links. Also inspect compressed metadata, repository URLs with allowlisted owners, and the scope of separated summary rows. A successful check of supported fields cannot rule out hidden content.

## Public source and synthetic checks

- Mix a healthy manuscript with empty, malformed and non-UTF-8 inputs. Compare each standalone command with directory mode. Check explicit template scans and the default exclusions.
- Compare an introductory BibTeX note with a plain citation. Inspect line numbers and verify that malformed records never reach a registry.
- Exercise multiline author fields and venue options, then compare an anonymous PDF trailer with embedded PTEX dictionaries, Latin-1 names and an indirect stream length.
- Try flat styled cells, escaped labels, parameter counts and a tie below second place. Keep merged layouts as separate controls.
- Compare multiple Type 3 descriptors with a missing TrueType font file. Review the number of warnings per PDF.
- Check profile selectors, quiet stdout, saved Markdown and private summaries on all routes. Never grant a hosted agent access to unredacted files.
- Optional manual comparison uses public arXiv source archives and PDFs for 2402.09353v6, 2106.09685v2 and 1706.03762v7. These archives are outside the distribution. The offline suite uses synthetic reductions and the documented benchmark fixtures.

## Final boundary checks

- Run the directory commands with a proposed report under the target, both directly and through a symlink. Confirm exit 2 and an unchanged directory listing. A sibling report should succeed.
- Try an allowlisted repository owner inside Markdown and TeX wrappers with an explicit denial. Confirm that the owner is flagged.
- Put apparent PDF object delimiters inside nested literal strings. Verify subsequent author fields are still read.
- Vary the XML prefix while preserving its namespace URI. Try CDATA and UTF-16 with and without a byte order mark. Invalid XML in a metadata stream must yield an explicit skip.

## Interactive and document regressions

- Keep stdin connected to an open terminal. Run the suite and try cite with an invalid contact option. Invalid flags must exit 2 before reading references.
- Verify detailed errors under quiet mode and redacted errors under summary mode. Compare all five commands and their saved reports.
- Test repeated PDF dictionaries and indirect author values from multiple revisions. Distinguish ordinary tool URLs from explicit denials. Check the FIG.PDF_TYPE3_FONT module in Markdown.
- Compare dated export banners with mixed citations. Exercise venue package suffixes, repeated column groups, bounded recursion and width-bearing table environments.
- The additional public comparisons use FlashAttention (2205.14135) and Mamba (2312.00752). The latter includes a revised figure PDF. The named-author revision tests are synthetic. Compare the README preview with the public documents and run the workflow commands in a disposable checkout.

## Compressed dictionaries and grouped headers

For a blind reproduction, record your own results before reading the counts below. Use the same public arXiv PDF and source archive bytes for each build. Extract regular non-hidden source files in a fresh directory without compiling them. Run tables on the extracted directory, and blind and figs on the separate PDF. Use strict mode and JSON. For the directory comparison count only PASS findings with rule TABLE.COLUMNS. These are data blocks, not entire tables. Multiple blocks can share a single header. Compare against the preceding maintenance build.

| Paper | arXiv ID | Object streams | Dictionary members | Blocks before | Blocks now |
|---|---|---:|---:|---:|---:|
| DoRA | 2402.09353 | 7 | 637 | 4 | 4 |
| LoRA | 2106.09685 | 10 | 860 | 3 | 11 |
| Transformer | 1706.03762 | 33 | 3193 | 1 | 1 |
| FlashAttention | 2205.14135 | 11 | 1005 | 1 | 1 |
| Mamba | 2312.00752 | 13 | 1123 | 9 | 11 |

All five PDFs also contain direct objects with matching IDs. Expect PDF_REVISIONS even after successful decompression. Dictionary members count extracted versions, including these overlaps. No additional distinct author leak is implied. Test hidden-only authors separately using the synthetic controls. Compare damaged indexes, oversized streams, unsupported filters, encrypted streams and the shared XMP budget. In the LoRA source, inspect expt.tex lines 187–188. The printed accuracy values 91.7 and 91.6 both carry bold markup. The latter triggers the strict best-value convention. Check the authors’ convention before editing. All 14 newly checked LoRA means are within the displayed tolerance.

### SHA-256 of the public inputs

| arXiv ID | Source archive | PDF |
|---|---|---|
| 1706.03762 | 2e7a7d9ee2520d22eb23dae0cb148e167be02a30d6cb3f11b1c67723194339c6 | bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697 |
| 2106.09685 | 27fa519827c168c565f05dc3905f7bc4191e73b2abce1f154672a6128c500805 | e9a0d3128767db616085dc0f4e6e455e672e89af823e8ed1282793682787395a |
| 2205.14135 | 2c66572466c11c0c4287afb2fc6eb35ebfe20fa99092cd18fc86eecd2f49a87f | ca7f9fda10b90fc05dd291a3accc85e9c1a4a860b99b31928dab03ed3fcb14e4 |
| 2312.00752 | e44586835a0845a837bff72905a6c2d9d5e8702f5f473ea299785064d80c5301 | adf70ed1803c85b1899dec3e21f3af0b124411439e8654b840ea65f7b9f52b2e |
| 2402.09353 | 4224c96ed2dc4bdcf6ae46c761a3813fcf88c6a90f9a59692b23ed6c3eba1e01 | f048986e4d0b1c5b0a3f6c3c709ab245a5bcb993aa92704d6170304b413f08a4 |
