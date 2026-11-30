# Superseded results (do not cite)

These were produced with pip's `--python-version` flag, which changes wheel tags and
Requires-Python but **not** environment markers (they were evaluated for the host Python 3.13).
That created false conflicts for cases whose Python differs from the host (found when uv and
Poetry, which evaluate markers correctly, disagreed on e.g. `numpy==1.22.4` + `pandas==2.0.3`
on Python 3.10). The corrected protocol runs pip under real interpreters; see `../corpus_*_v3*`.
Kept for transparency; summary numbers from these files must not be used.
