#!/bin/bash
# Run the timing-sensitive suites sequentially, waiting for a quiet machine first.
# Usage: benchmarks/run_timing_suite.sh [max_load] [max_wait_seconds]
# Records the 1-minute load average before every suite in benchmarks/results/timing_loadavg.log.
cd "$(dirname "$0")/.." || exit 1
MAX_LOAD=${1:-4}; MAX_WAIT=${2:-1800}
export TMPDIR="$PWD/.bench-tmp"; mkdir -p "$TMPDIR"
PY=.venv/bin/python
waited=0
while [ "$(cut -d' ' -f1 /proc/loadavg | cut -d. -f1)" -ge "$MAX_LOAD" ] && [ "$waited" -lt "$MAX_WAIT" ]; do sleep 20; waited=$((waited+20)); done
log=benchmarks/results/timing_loadavg.log; : > "$log"
run() { echo "$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) start $1" >> "$log"; shift; "$@" > /dev/null 2>&1; echo "$(date -u +%FT%TZ) load=$(cut -d' ' -f1-3 /proc/loadavg) end" >> "$log"; }
run cli_startup   $PY benchmarks/bench_cli_startup.py --runs 30 --label cli_startup
run runtime       $PY benchmarks/bench_runtime.py --calls 1500 --pkgs 5 25 --label runtime
run matrix_tools  $PY benchmarks/bench_matrix_tools.py --reps 3 --label matrix_tools
run scaling       $PY benchmarks/bench_scaling.py --label scaling_final --sizes 10 100 1000 10000 --skip-analysis-resolver
echo finished >> "$log"
