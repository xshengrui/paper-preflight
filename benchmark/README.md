# Offline regression data

Run `python benchmark/replay.py` from the source root. The script expects some inputs to fail strict checks. A zero return from the script means all expected outcomes were reproduced.

## Displayed means

Source: Liu et al., [DoRA, ICML 2024](https://proceedings.mlr.press/v235/liu24bn.html), [Table 1, arXiv v6](https://arxiv.org/html/2402.09353v6), [LaTeX source](https://arxiv.org/src/2402.09353v6). Credit for the excerpt and the table data belongs to the original authors. The project MIT license applies to the implementation. The input file is `tables/llama_commonsense.tex` with SHA-256 `ec4fc472ebb563df67d94c7b2c8d314c4bb18496f6b22ed5a2d2e6c6817f86ac`.

- `dora-raw.tex` keeps lines 10 through 19 with trailing spaces removed and a closing tabular delimiter added. It contains a merged-cell command, custom macros and a preamble wider than the header. Expect a single skip. This run checks fallback behavior only.
- `dora-flat.tex` takes the last nine numeric entries of each source line 13 through 31. They are eight displayed scores followed by the displayed average. The source line number replaces the model label. Parameter counts, grouping commands, uncertainty about model labels and font styling are excluded. No displayed numbers were corrected.
- 18 of 19 displayed means fall within the half-last-place tolerance. For the Parallel adapter on LLaMA-13B (source line 22, fixture line 13), the displayed inputs average 81.475 and the reported value is 81.4. The difference exceeds 0.05. Original unrounded measurements could explain the gap. This is a manual review item.
- `dora.bib` selects published PMLR metadata with the arXiv identifier added. `dora.json` is a hand-curated replay record from the above bibliographic information. It does not represent a fresh registry response.

## Citation snapshots

The examples directory carries the public Research Cite Guard 2.0.2 regression files. Despite its historical filename, benchmark_30.bib contains 42 records. With title replay enabled there are 39 distinct lookups, 37 review, three mismatch, one invalid and one ambiguous. Without title replay five records remain unverified. The original run.json records historical attempts. report.json and report.md preserve that historical live report with the old pending status label migrated to unverified. No live registry calls are required for reproduction.

## Synthetic controls

The leaks fixture contains six blocking markers and one public repository warning. The plot and preview contain the same synthetic curves at 1200 and 600 pixels wide. Their declared densities deliberately run counter to their effective DPI. The SVG references the PNG. The single-page PDF contains the 1200-pixel plot at 240 DPI. It lacks visible font descriptors. All images are local. To redraw them, run `python tools/artwork.py REGULAR.ttf BOLD.ttf` in a separate environment with Pillow installed. Tests use the included images as-is.
