# Recommendation

**Run `openai.gpt-6-luna` alone, with the stable part of the prompt first and everything that changes at the end. A person reviews only the final fix.**

All numbers: 10 bench tasks × 3 runs per configuration, from `results/summary.csv`.

| Configuration | Solved | Model cost per solved task | Full cost per solved task | Latency |
|---|---|---|---|---|
| **luna alone (baseline)** | **30/30** | **$0.0015** | **$10.00** | 21 s |
| luna, changing line last | 30/30 | $0.0015 | $10.00 | 20 s |
| luna, changing line first | 30/30 | $0.0047 | $10.01 | 28 s |
| cascade gpt-4o-mini → luna | 30/30 | $0.0063 | $10.01 | 47 s |
| gpt-4o-mini alone | 14/30 | $0.0129 | $32.87 | 34 s |

**What it saves.** Compared to the provided luna baseline: nothing, because the baseline already has a stable prefix, and neither lever beats it. Compared to the alternatives, at 30/30 solved:

- 68% of the model cost against a prompt with one changing line at the start (cached share 78% instead of 0%).
- 76% of the model cost against the cascade. Its signal worked (0 wrong accepts, 3 needless escalations), but 17 of 30 tasks paid for both models. The weak model is not cheaper, so there is nothing to save by trying it first.
- 88% of the model cost against gpt-4o-mini alone, which also solves only 14/30.

**Do not retry the weak model.** On the 6 tasks it usually fails (18 trajectories per variant, up to 3 attempts), retries in the same context rescued 2 of 11 failed first attempts, fresh attempts 0 of 12. In total: 9/18 solved for $0.53 and 6/18 for $0.40. This does not show that one variant is better: 7 and 6 of these successes came from the first attempt, where both variants do the same. In the cascade, luna solved all 14 tasks the weak model had really failed.

**The model is not the expensive part.** One review costs $10, the model calls of a task less than a cent. A configuration is worth its price if it avoids a failed fix.

## Limits of this measurement

- 10 small bugs in one project. 30/30 does not mean 100% on harder tasks; there a cascade to a stronger model could pay off.
- Human cost is our least trustworthy number: it is an assumption from `pricing.json` (10 minutes at $60/h), and it dominates the total.
- Latency depends on the gateway load that evening. Pauses caused by the rate limit are subtracted.
- The retry tasks were selected because the weak model failed them, so those success rates do not describe the whole bench.
