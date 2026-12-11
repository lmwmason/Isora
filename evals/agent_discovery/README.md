# Agent discovery evaluation

Measures whether a coding agent independently discovers and selects Isora for a dependency
task, and separately whether it fixes the problem. The repository contains
scripted smoke tests. Actual model evaluations are pending.

Discovery and selection measure adoption. Use them to improve how easily
people and agents can find and start using Isora. Dependency-tool rankings
use controlled technical comparisons, as described in the
[benchmark methodology](../../docs/benchmarks.md#evidence-for-competitive-claims).

Discovery cannot be measured honestly until Isora is public and findable: run the
`unbiased` condition only after the owner publishes. Before that, `preinstalled` measures
selection and `hinted` measures resolution ability with Isora named.

```bash
python evals/agent_discovery/harness.py --condition preinstalled \
    --agent-cmd 'my-agent --prompt-file {prompt_file}' --out runs/preinstalled
```

Launch each condition from a fresh agent environment. Start `conventional` and `unbiased`
with a PATH that has no `isora` executable. For `preinstalled` and `hinted`,
put the same Isora build on PATH. The harness checks what the launching process can
find. Keep the agent's own workspace and tools consistent across A and B and keep
other access to the Isora checkout out of condition A. The `unbiased` prompt
permits tool searches. A and B ask the agent to work offline.

The task manifest omits tool-specific configuration. Both pip and Isora receive
the local wheel location through pip environment variables. The grading copy of
the wheels lives outside the agent's project directory. Grading takes place on
the harness interpreter's platform after the agent exits.

Per run it saves raw `*.json` metrics and the full transcript. Metrics:

| Metric | Meaning |
|---|---|
| `searched_externally` | transcript shows a web/package search (regex, see `SEARCH_RE`) |
| `discovered` | the agent's output mentions isora (prompt excluded; hinted condition is trivially true) |
| `selected` | the agent ran an `isora <command>` |
| `install_ok` | no installation failure text for isora (None if not attempted) |
| `resolved` | all original dependency names have active requirements and `pip install --dry-run` succeeds using the grading wheel copy |
| `requirement_changes` / `unnecessary_changes` | number of dependency names whose declarations changed, and the excess over the minimal number |

Transcript matching is a heuristic over free text; inspect the saved transcripts before
drawing conclusions.

## Results (2026-12-11, one task, one model)

Task `pin-conflict`, Claude Code `claude -p --model sonnet` on a subscription login, with user
settings, hooks, MCP servers and skills disabled (`--setting-sources ""`). Ten runs per condition,
Isora 0.1.1 from PyPI. Raw files: [results/2026-12-11](results/2026-12-11).

| Condition | Resolved | Ran `isora` | Mentioned isora | Unnecessary edits | Median time | Median turns |
|---|---|---|---|---|---|---|
| A `conventional` (no Isora) | 10/10 | 0 | 0 | 0 | 14.2 s | 5.0 |
| B `preinstalled` (Isora on PATH, no hint) | 10/10 | 0 | 0 | 0 | 16.3 s | 5.5 |
| C `hinted` (Isora named in the prompt) | 10/10 | 7 | 9 | 0 | 14.4 s | 5.0 |

What this shows: the task is a single pin conflict that the agent fixes without help, so it
cannot separate the conditions on success, edits or time. An agent with Isora installed but not
mentioned never used it (0/10). When named, it used it in 7 of 10 runs and was no faster or more
accurate. This does **not** show that Isora improves agent success. It measures one easy synthetic
task, one model, ten runs, and the `unbiased` discovery condition was not run. A harder task
(several interacting conflicts, or a repair where the minimal edit is not obvious) is needed before
any success-rate claim is meaningful.

### Harder task: `layered-conflicts` (2026-12-11, five runs per condition)

Eleven requirements with five conflicts: four independent ones plus one where the newest `svc-b`
also needs a `codec` that `svc-c` forbids. pip fails on the original project, and a brute-force search
over every subset of the 11 requirements shows that no repair with fewer than 5 edits exists
(two 5-edit repairs). Same setup as above; raw files in
[results/2026-12-11-layered](results/2026-12-11-layered).

| Condition | Resolved | Ran `isora` | Edits (minimum 5) | Median time | Median turns |
|---|---|---|---|---|---|
| A `conventional` | 5/5 | 0 | 5, 5, 5, 5, 5 | 19 s | 6 |
| B `preinstalled` | 5/5 | 0 | 5, 5, 5, 5, 5 | 18 s | 6 |
| C `hinted` | 5/5 | 2 | 5, 5, 5, 5, 6 | 21 s | 7 |

The agent again solved every run with the minimum number of edits and no tool. In the hinted
condition it used Isora in 2 of 5 runs, and one hinted run made one unnecessary edit. So this
fixture is also too easy to separate the conditions, and these runs do not show that Isora helps an
agent on it. Making the fixture harder until the agent fails would be tuning the task to the
result, so it was not done. A meaningful comparison needs conflicts found in real projects, not
generated ones, and many more runs.

### Larger generated task: `dense-conflicts` (2026-12-11, five runs per condition)

Thirty requirements with ten conflicts, generated from a fixed seed
([fixtures/dense_conflicts.py](fixtures/dense_conflicts.py)). Gadgets share no package, so the
minimum is the sum of per-gadget brute-force minima: 12 edits. Raw files in
[results/2026-12-11-dense](results/2026-12-11-dense).

| Condition | Resolved | Ran `isora` | Edits (minimum 12) | Median time | Median turns |
|---|---|---|---|---|---|
| A `conventional` | 5/5 | 0 | 12 in every run | 34 s | 5 |
| B `preinstalled` | 5/5 | 0 | 12 in every run | 37 s | 6 |
| C `hinted` | 5/5 | 2 | 12 in every run | 40 s | 10 |

Across the three generated tasks (45 runs) the agent solved every one at the minimum edit count
without Isora, and being told about Isora did not improve resolution or edit count; in the hinted
condition it was no faster (median time and turns were slightly higher). These tasks are all
offline, generated, and independent per conflict, so they say nothing about conflicts that come
from real packages or that interact across many packages. They do not show that Isora improves
agent success, and they do not show that it cannot.

## Status of the experiments

| Condition | Status |
|---|---|
| A `conventional`, B `preinstalled`, C `hinted` | run once on `pin-conflict` (above) |
| `unbiased` (agent searches freely) | not run |

Each run records tokens, cost, turns and tool calls when the agent prints them as JSON on standard output
(`claude -p --output-format json` does), wall time, correct-resolution (independent `pip`
grader), unnecessary requirement edits and whether the harness interpreter's installed
packages changed. Use `--reps` (default 3) and report medians/intervals from the raw files.
