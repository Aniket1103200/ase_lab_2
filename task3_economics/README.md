# Task 3: What does this actually cost?

| File | Content |
|---|---|
| `levers.py` | lever 1 (prefix caching: `status_first` / `status_last`), lever 2 (`cascade`), retry loops |
| `cost_report.py` | reads the logs, writes every number we report. Its docstring explains all formulas |
| `run_all.sh` | runs all measurements, then the cost report |
| `recommendation.md` | which configuration we would run, and the limits |
| `logs/`, `results/` | created by `run_all.sh`. The `workspace*` folders are removed from the submitted logs |

`mini_agent/` and `tools.py` are unchanged.

## Reproduce

Linux or WSL, in the university network or VPN, key in `.env`, from the lab folder:

```bash
uv sync
PYTHON=.venv/bin/python bash task3_economics/run_all.sh
```

Recompute all tables from the submitted logs, without the gateway:

```bash
python task3_economics/cost_report.py task3_economics/logs --out task3_economics/results
```

## What is measured (bench suite, 3 runs per configuration)

| Configuration | Purpose |
|---|---|
| `baseline_luna`, `baseline_mini` | the provided agent with each model |
| `status_first` vs. `status_last` | same content, changing line at the start or at the end of the prompt |
| `cascade` | gpt-4o-mini first, escalate to luna |
| `retry_same` vs. `retry_fresh` | up to 3 attempts with gpt-4o-mini, on the tasks it failed in at least 2 of 3 baseline runs (`results/retry_tasks.txt`) |

**Prefix caching.** The provided agent already puts the stable part first. The fair comparison is therefore
`status_first` against `status_last`: it shows what a badly ordered prompt costs, not a saving over the baseline.

**Escalation signal of the cascade.** Escalate if the weak model did not submit, changed `tests/`, changed
nothing in `src/`, fails the project's tests or lint, or if one luna call rejects the diff. The last one is needed
because the project's tests pass before and after the fix on issue-only tasks. The hidden check is only
recorded, to count wrong accepts and needless escalations. It never decides.

**Retry signal.** The hidden check decides whether an attempt failed. The agent only sees "rejected".
Both variants get 30 steps per attempt and stop at the first success.

**Human review.** A person reviews only the final output of a task: one review per task, plus rework if it failed.

**Our runs.** 8 December 2026, WSL2 (Ubuntu 20.04, Python 3.12), `--cache-mode off`, $1.53 in total. WSL could not
reach the gateway directly, so the encrypted connection went through a small local relay on the same laptop.
Five configurations in parallel hit the limit of 100 requests per minute; the 60 s pauses are subtracted from the
latency (`rate_limit_wait_s`). The `wall_clock_s` in `result.json` still contains them.

## Limits

- The gateway bills uncached luna input slightly below `pricing.json` when a call is too short to be cached. We use
  `pricing.json`, as required: $1.531 in total, the gateway billed $1.529.
- Two `retry_same` trajectories ended at the token budget (1.2M prompt tokens per task, the same for both variants).
- Infrastructure and human cost are measured time or counts multiplied by the shared estimates in `pricing.json`.
- The component split is an estimate: local token counts scaled to the billed tokens, cached tokens assigned
  from the front of the prompt. The total cost does not depend on it.
- The judge is a model opinion, not a test.
- The retry tasks were selected because the weak model failed them, so the success rates there say nothing
  about the whole bench.
- `retry_same` ends early if the model answers without a tool call three times in the whole conversation;
  `retry_fresh` allows that per attempt.
