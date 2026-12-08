#!/usr/bin/env bash
# All Task 3 measurements. Run in Linux/WSL, in the university network or VPN:
#   bash task3_economics/run_all.sh            real runs (RUNS=3 per configuration)
#   MODEL=fake RUNS=1 bash task3_economics/run_all.sh      free dry run, not a measurement
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON=${PYTHON:-python}
RUNS=${RUNS:-3}
STRONG=${MODEL:-openai.gpt-6-luna}
WEAK=${MODEL:-openai.gpt-4o-mini}
T3=task3_economics
LOGS=$T3/logs
[ "$STRONG" = fake ] && LOGS=$T3/fake_check/logs
OUT=$(dirname "$LOGS")/results
# New for every start: otherwise the gateway could answer a repeated evaluation from its own cache
SALT=$(date +%d%H%M%S)

if [ "$STRONG" != fake ] && [ "$(uname -s)" != Linux ] && [ "$(uname -s)" != Darwin ]; then
  echo "Use Linux or WSL: on Windows a project test (executable bit) always fails, so every task counts as failed." >&2
  exit 1
fi
if [ -e "$LOGS" ]; then
  echo "$LOGS already exists. Move it away first, so old and new runs are not mixed." >&2
  exit 1
fi
mkdir -p "$LOGS" "$OUT"

bench() {  # bench <config name> <model> [runner options]
  local name=$1 model=$2
  shift 2
  "$PYTHON" -m mini_agent.runner bench --model "$model" --runs "$RUNS" --cache-mode off --cache-salt "$SALT" \
    --extra-modules $T3/levers.py --run-dir "$LOGS/$name" --out "$OUT/runner_$name.json" "$@" \
    > "$LOGS/$name.txt" 2>&1 && echo "done: $name" || { echo "FAILED: $name, see $LOGS/$name.txt"; return 1; }
}

wait_all() {  # wait for the given process ids, fail if one of them failed
  local failed=0
  for pid in "$@"; do wait "$pid" || failed=1; done
  return $failed
}

echo "1/3 baselines and levers (5 processes in parallel)"
pids=()
bench baseline_luna  "$STRONG" & pids+=($!)
bench baseline_mini  "$WEAK"   & pids+=($!)
bench status_first   "$STRONG" --policy status_first & pids+=($!)
bench status_last    "$STRONG" --policy status_last & pids+=($!)
bench cascade        "$STRONG" --loop cascade & pids+=($!)
wait_all "${pids[@]}"

# The retry measurement uses the tasks that the weak model failed in at least half of its baseline runs
TASKS=$("$PYTHON" - "$OUT/runner_baseline_mini.json" <<'EOF'
import collections, json, sys
results = collections.defaultdict(list)
for row in json.load(open(sys.argv[1], encoding="utf-8"))["rows"]:
    results[row["task_id"]].append(row["success"])
print(",".join(task for task, ok in results.items() if sum(ok) <= len(ok) / 2))
EOF
)
[ "$STRONG" = fake ] && TASKS=bench01_to_str_none
echo "2/3 retry measurement on: ${TASKS:-no task}"
echo "$TASKS" > "$OUT/retry_tasks.txt"
if [ -n "$TASKS" ]; then
  pids=()
  for loop in retry_same retry_fresh; do
    bench $loop "$WEAK" --loop $loop --loop-options '{"attempts": 3}' --tasks "$TASKS" \
      --max-prompt-tokens 1200000 & pids+=($!)
  done
  wait_all "${pids[@]}"
fi

echo "3/3 cost report"
"$PYTHON" $T3/cost_report.py "$LOGS" --out "$OUT"
