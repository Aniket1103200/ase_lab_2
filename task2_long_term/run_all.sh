#!/usr/bin/env bash
# Task 2: the complete evaluation (M0, M1, M2 with the mitigation, M1 and M2 without it), then the analysis.
#
#   bash task2_long_term/run_all.sh               # real runs: openai.gpt-6-luna, 2 runs each, cache off
#   MODEL=fake RUNS=1 bash task2_long_term/run_all.sh   # free dry run of the whole pipeline (not a measurement)
#
# Needs the university network or VPN and your key in .env. 5 configurations x 2 runs x 6 tasks with luna
# cost roughly $0.10-0.20 in total.
set -euo pipefail
cd "$(dirname "$0")/.."

RUNS="${RUNS:-2}"
MODEL="${MODEL:-}"
STAMP="${STAMP:-$(date +%Y%m%d_%H%M%S)}"
LOGS="task2_long_term/logs/eval_${STAMP}"
RESULTS="task2_long_term/results/eval_${STAMP}"
MODEL_ARG=()
[ -n "$MODEL" ] && MODEL_ARG=(--model "$MODEL")
CACHE_ARG=(--cache-mode off)
[ "$MODEL" = "fake" ] && CACHE_ARG=()

# the repository lost the executable bit of the check runner; without it every project test run fails
chmod +x environment/lumen/run_checks.sh

run() {  # run <config> <memory> <memory-options>
  echo "=== $1 ($2 $3)"
  uv run python -m mini_agent.runner sequence --memory "$2" --memory-options "$3" --runs "$RUNS" \
    ${MODEL_ARG[@]+"${MODEL_ARG[@]}"} ${CACHE_ARG[@]+"${CACHE_ARG[@]}"} --extra-modules task2_long_term/memory.py \
    --run-dir "$LOGS/$1_runs" --out "$RESULTS/$1.json"
}

run m0_none        none          '{}'
run m1_file        memory_file   '{}'
run m2_store       memory_store  '{}'
run m1_file_nomit  memory_file   '{"mitigation": false}'
run m2_store_nomit memory_store  '{"mitigation": false}'

uv run --with matplotlib python -m task2_long_term.evaluate --stamp "$STAMP"
echo "done: $RESULTS"
