# Agent discovery evaluation

Measures whether a coding agent independently discovers and selects Isora for a dependency
task, and separately whether it fixes the problem. **No results are recorded in this
repository.** The harness only executes the agent command you give it.

Discovery cannot be measured honestly until Isora is public and findable: run the
`unbiased` condition only after the owner publishes. Before that, `preinstalled` measures
selection and `hinted` measures resolution ability with Isora named.

```bash
python evals/agent_discovery/harness.py --condition preinstalled \
    --agent-cmd 'my-agent --prompt-file {prompt_file}' --out runs/preinstalled
```

Per run it saves raw `*.json` metrics and the full transcript. Metrics:

| Metric | Meaning |
|---|---|
| `searched_externally` | transcript shows a web/package search (regex, see `SEARCH_RE`) |
| `discovered` | the agent's output mentions isora (prompt excluded; hinted condition is trivially true) |
| `selected` | the agent ran an `isora <command>` |
| `install_ok` | no installation failure text for isora (None if not attempted) |
| `resolved` | independent grader: `pip install --dry-run` from `./wheels` succeeds |
| `requirement_changes` / `unnecessary_changes` | edits to declared requirements vs the minimal number |

Transcript matching is a heuristic over free text; inspect the saved transcripts before
drawing conclusions.

## Status of the three experiments (be explicit)

| Condition | Meaning | Status |
|---|---|---|
| A `conventional` | agent without Isora, same prompt | **pending**: not run (needs an agent command and an owner-approved model budget; billed model sessions are not started autonomously) |
| B `preinstalled` / `hinted` | agent has Isora available or named | **pending**, same reason |
| C `unbiased` | agent searches freely | **blocked** until Isora is public; discovery cannot be measured before then |

Each run records tokens, cost, turns and tool calls when the agent prints them as JSON
(`claude -p --output-format json` does), wall time, correct-resolution (independent `pip`
grader), unnecessary requirement edits and whether the harness interpreter's installed
packages changed. Use `--reps` (default 3) and report medians/intervals from the raw files.
