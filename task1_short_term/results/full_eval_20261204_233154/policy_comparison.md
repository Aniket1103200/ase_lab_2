# Policy Comparison

Seven `explore` tasks, three independent runs per policy. All metrics below are
computed from runner-generated result files. No token counts or outcomes are estimated.

## Setup

- Tasks: 7 (`explore_closed_todos, explore_dead_config, explore_deprecated_api, explore_legacy_untested, explore_name_mismatch, explore_unused_stages, explore_wrong_docstrings`)
- Runs per policy: 3
- Task-runs per policy: 21
- Context limit: 8,000 tokens
- Max steps: 30
- Cache mode: `off`; all reported cache-hit counts are zero.
- Gateway model observed in the runner logs: `openai.gpt-6-luna`.
- Gateway call counts in the result files were cross-checked against `llm.jsonl`: P0 97, P1 170, P2 143, P3 142; every logged call has `from_cache=false`.

### Result files

| Policy                   | Result file                                                                      | Policy options                                           |
| ------------------------ | -------------------------------------------------------------------------------- | -------------------------------------------------------- |
| P0 - Full Replay         | `task1_short_term\results\full_eval_20261204_233154\p0_full_replay.json`         | `{}`                                                     |
| P1 - Sliding Window      | `task1_short_term\results\full_eval_20261204_233154\p1_sliding_window.json`      | `{"keep_last_steps": 6}`                                 |
| P2 - Observation Shaping | `task1_short_term\results\full_eval_20261204_233154\p2_observation_shaping.json` | `{"max_observation_tokens": 400, "keep_recent_full": 2}` |
| P3 - Compaction          | `task1_short_term\results\full_eval_20261204_233154\p3_compaction.json`          | `{"max_context_tokens": 6000, "keep_recent_steps": 4}`   |

## Aggregate Metrics

| Policy                   | Success rate | Pass@1 | Pass@3 | Prompt tokens | Completion tokens | Peak context (max) | Mean steps | Wall-clock | Gateway calls |
| ------------------------ | -----------: | -----: | -----: | ------------: | ----------------: | -----------------: | ---------: | ---------: | ------------: |
| P0 - Full Replay         |        76.2% |  76.2% |  85.7% |       278,376 |            12,292 |             10,474 |       4.81 |    294.2 s |            97 |
| P1 - Sliding Window      |        85.7% |  85.7% |  85.7% |       673,158 |            24,174 |              6,862 |       8.10 |    561.8 s |           170 |
| P2 - Observation Shaping |        76.2% |  76.2% |  85.7% |       475,065 |            18,779 |              9,757 |       7.00 |    404.2 s |           143 |
| P3 - Compaction          |        66.7% |  66.7% |  71.4% |       457,179 |            18,595 |              9,450 |       6.29 |    521.5 s |           142 |

## Context And Execution Details

| Policy                   | Mean peak context | Context-limit failures | Max-step failures | Compactions | Cache hits | Tasks solved at least once |
| ------------------------ | ----------------: | ---------------------: | ----------------: | ----------: | ---------: | -------------------------: |
| P0 - Full Replay         |             5,514 |                      4 |                 0 |           0 |          0 |                        6/7 |
| P1 - Sliding Window      |             4,912 |                      0 |                 0 |           0 |          0 |                        6/7 |
| P2 - Observation Shaping |             4,865 |                      4 |                 0 |           0 |          0 |                        6/7 |
| P3 - Compaction          |             5,629 |                      5 |                 1 |          15 |          0 |                        5/7 |

## Per-Task Success Counts

Entries show successes out of the three runs. Pass@3 is the fraction of tasks
with at least one successful run.

| Task                     |  P0 |  P1 |  P2 |  P3 |
| ------------------------ | --: | --: | --: | --: |
| explore_closed_todos     |   3 |   3 |   3 |   3 |
| explore_dead_config      |   3 |   3 |   3 |   2 |
| explore_deprecated_api   |   3 |   3 |   3 |   3 |
| explore_legacy_untested  |   3 |   3 |   3 |   3 |
| explore_name_mismatch    |   3 |   3 |   3 |   3 |
| explore_unused_stages    |   0 |   0 |   0 |   0 |
| explore_wrong_docstrings |   1 |   3 |   1 |   0 |

## Interpretation

- **Pass@1 best:** P1 - Sliding Window at 85.7%.
- **Pass@3 best:** P0 - Full Replay, P1 - Sliding Window, P2 - Observation Shaping at 85.7% (6/7 tasks).
- **Lowest prompt-token use:** P0 - Full Replay at 278,376 tokens.
- **Fewest gateway calls:** P0 - Full Replay at 97 calls.
- Differences are small in absolute task terms: with seven tasks, one task is 14.3 percentage points of Pass@3 coverage and 4.8 percentage points of overall success rate.
- The lowest-token total belongs to P0 partly because 4 context-limit terminations cut runs short; treat that total as the cost of failure, not efficiency.

## Gateway Call Estimate

- Planning upper bound without compaction side calls: `4 policies x 7 tasks x 3 runs x 30 max steps = 2,520` calls.
- Actual gateway calls observed in the runner results: **552** (cache hits: 0).

## Commands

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

## Metric Definitions

- **Success rate:** successful task-runs divided by all task-runs.
- **Pass@1:** mean of the three per-run success rates.
- **Pass@3:** fraction of the seven tasks solved successfully in at least one of the three runs. This is task-level coverage across three runs, not the unbiased pass@k estimator.
- **Prompt tokens:** sum of `prompt_tokens` over all task-runs.
- **Completion tokens:** sum of `completion_tokens` over all task-runs.
- **Peak context size:** maximum `peak_context_tokens` over all task-runs.
- **Wall-clock:** runner `summary.wall_clock_s`, including runner overhead.
- **Gateway calls:** sum of per-task `calls`; `cache_hits` is zero because the runs used `--cache-mode off`.
