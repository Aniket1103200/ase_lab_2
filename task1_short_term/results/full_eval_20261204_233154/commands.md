```bash
STAMP=20261204_233154

uv run python -m mini_agent.runner explore \
  --policy full_replay \
  --runs 3 \
  --cache-mode off \
  --run-dir task1_short_term/logs/full_eval_$STAMP/p0_runs \
  --out task1_short_term/results/full_eval_$STAMP/p0_full_replay.json

uv run python -m mini_agent.runner explore \
  --policy sliding_window \
  --policy-options '{"keep_last_steps": 6}' \
  --runs 3 \
  --cache-mode off \
  --run-dir task1_short_term/logs/full_eval_$STAMP/p1_runs \
  --out task1_short_term/results/full_eval_$STAMP/p1_sliding_window.json \
  --extra-modules task1_short_term/policies.py

uv run python -m mini_agent.runner explore \
  --policy observation_shaping \
  --policy-options '{"max_observation_tokens": 400, "keep_recent_full": 2}' \
  --runs 3 \
  --cache-mode off \
  --run-dir task1_short_term/logs/full_eval_$STAMP/p2_runs \
  --out task1_short_term/results/full_eval_$STAMP/p2_observation_shaping.json \
  --extra-modules task1_short_term/policies.py

uv run python -m mini_agent.runner explore \
  --policy compaction_scratchpad \
  --policy-options '{"max_context_tokens": 6000, "keep_recent_steps": 4}' \
  --runs 3 \
  --cache-mode off \
  --run-dir task1_short_term/logs/full_eval_$STAMP/p3_runs \
  --out task1_short_term/results/full_eval_$STAMP/p3_compaction.json \
  --extra-modules task1_short_term/policies.py

uv run python -m task1_short_term.evaluate \
  --p0 task1_short_term/results/full_eval_$STAMP/p0_full_replay.json \
  --p1 task1_short_term/results/full_eval_$STAMP/p1_sliding_window.json \
  --p2 task1_short_term/results/full_eval_$STAMP/p2_observation_shaping.json \
  --p3 task1_short_term/results/full_eval_$STAMP/p3_compaction.json \
  --out-dir task1_short_term/results/full_eval_$STAMP \
  --commands-file task1_short_term/results/full_eval_$STAMP/commands.md
```
