# Real-world dependency-conflict corpus

168 public GitHub issues in which a user pasted pip's "Cannot install ... because these package
versions have conflicting dependencies" message, for ecosystems: NumPy, SciPy, pandas, PyTorch,
TensorFlow, Transformers, FastAPI, Pydantic, LangChain, OpenCV, Jupyter, ComfyUI.
`cases.json` stores only parsed facts: URL, date, title, reconstructed requirements, the
`depends on` lines from the message, reported/assumed Python, and a dev/held-out label. No
issue text and no user names are stored.

## How the cases were chosen (fixed before any evaluation; `harvest.py`)

1. Per ecosystem, two phrases (`"conflicting dependencies"`, `"ResolutionImpossible"`) searched
   with GitHub's default ranking, first 300 results each.
2. Keep a report iff pip's message is present and >= 2 requirements can be reconstructed;
   cap 16 per ecosystem in search order (the cap, and all discards with reasons, are in
   `cases.json` -> `stats`). Jupyter (4) and ComfyUI (4) had few parseable reports.
3. Split by `sha1(issue URL)` parity: 78 `dev`, 90 `heldout`. The held-out split was
   evaluated once, after the code was frozen and committed; development used `dev` only.

## Known weaknesses of this corpus (read before citing any number)

* **Selection bias**: only users who pasted pip's error into a public issue; search ranking
  decides which 16 per ecosystem. Ecosystem counts are balanced by construction, not by
  real-world frequency.
* **Reconstructed roots**: the issue gives pip's *candidate pins*, not the user's original
  constraints. 49 cases have roots stated in the report (`cannot-install-line`,
  `message-and-user-requested`); 119 use `low-confidence-first-listed-version` (packages
  from "X 1.2 depends on ..." lines, pinned to the first listed version, which is a guess).
  Results are reported separately for the two groups.
* **No ground-truth repair**: `known_resolution` is `null` for all cases; we did not extract
  maintainers' answers. "Unnecessary changes" is therefore measured against the smallest
  repair Isora itself found, which is a weak, self-referential yardstick.
* **Reproduction environment**: pip against PyPI as of the issue date (`--uploaded-prior-to`),
  wheels only (`--only-binary=:all:`), Linux x86_64 tags, Python = reported else the newest
  release at that date, with a fixed fallback list 3.12, 3.11, 3.10, 3.9. Reported platform
  (Windows/macOS) is recorded but not emulated. Anything needing an sdist (no wheel) is
  "unsupported" and cannot be evaluated without executing build code: this is the dominant
  reason cases do not reproduce.
* Reports on today's PyPI differ from those at the time (yanks, metadata corrections).

## Reproduce

```bash
python benchmarks/corpus/harvest.py                       # needs `gh auth login`; rewrites cases.json
python benchmarks/corpus/run_corpus.py --split dev --jobs 4
python benchmarks/corpus/run_corpus.py --split heldout --jobs 4    # run once, after freezing code
python benchmarks/corpus/analyze.py benchmarks/results/corpus_heldout.json
```
Search results change over time, so re-harvesting produces a different corpus; use the committed
`cases.json` to reproduce reported numbers. Network and live PyPI are required.
