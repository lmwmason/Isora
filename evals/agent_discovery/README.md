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

## Status of the three experiments (be explicit)

| Condition | Meaning | Status |
|---|---|---|
| A `conventional` | agent without Isora, same prompt | **pending**: not run (needs an agent command and an owner-approved model budget; billed model sessions are not started autonomously) |
| B `preinstalled` / `hinted` | Isora is installed, with an explicit prompt hint only for `hinted` | **pending**, same reason |
| C `unbiased` | agent searches freely | **blocked** until Isora is public; discovery cannot be measured before then |

Each run records tokens, cost, turns and tool calls when the agent prints them as JSON on standard output
(`claude -p --output-format json` does), wall time, correct-resolution (independent `pip`
grader), unnecessary requirement edits and whether the harness interpreter's installed
packages changed. Use `--reps` (default 3) and report medians/intervals from the raw files.
