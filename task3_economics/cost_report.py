"""Cost report: reads agent logs and says what they cost. Standard library only.

    python task3_economics/cost_report.py task3_economics/logs --out task3_economics/results
    python task3_economics/cost_report.py runs --out some_folder        # Task 1 and 2 runs work too

Output:
    summary.csv / summary.json   one row per configuration (the lever comparison)
    trajectories.csv             one row per trajectory (one task in one run)
    longest_<config>.csv         call by call: the trajectory with the most calls of each configuration

How the numbers are made
  Call cost    (prompt - cached) * input price + cached * cached price + completion * output price,
               with the token counts billed by the gateway and the prices from pricing.json.
  Components   The log has a local token estimate per message. We scale the estimates of a call so that
               they add up to its billed prompt tokens. Cached tokens are assigned from the front of the
               prompt (tool schemas, then the messages in order), because the gateway caches prefixes.
  Latency      Wall-clock time without the 60 s pauses after a rate limit (429): they come from running five
               configurations at once on one key, not from the configuration. `rate_limit_wait_s` has them.
  Replayed     An observation is "new" in the first call that sends it, and "replayed" in every later call.

The four terms of the cost model
  1 calls           measured   model calls of the final attempt, plus judge/summary/memory calls
  2 infrastructure  estimated  measured wall-clock time * compute_per_hour
  3 retries         measured   model calls of earlier attempts that were thrown away or rejected
  4 human           estimated  one review per task (a person only sees the final output), plus rework
                               for every task that failed in the end
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

LAB = Path(__file__).resolve().parent.parent
RATE_LIMIT_WAIT_S = 60  # what the client waits after a 429: the gateway's Retry-After is always >= 60 s here
COMPONENTS = ["system_prompt", "tool_schemas", "task", "memory_notes", "new_observations",
              "replayed_observations", "replayed_assistant", "side_calls", "output"]


def read_log(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def call_cost(call: dict, prices: dict) -> float:
    price, usage = prices[call["model"]], call["usage"]
    prompt, cached = usage.get("prompt_tokens") or 0, usage.get("cached_prompt_tokens") or 0
    return ((prompt - cached) * price["input_per_1m"] + cached * price["cached_input_per_1m"]
            + (usage.get("completion_tokens") or 0) * price["output_per_1m"]) / 1e6


def prompt_parts(call: dict) -> list[tuple[str, int]]:
    """(component, estimated tokens) for every part of the prompt, in prompt order."""
    messages, sizes = call["messages"], [m["tokens"] for m in call["message_tokens"]]
    if not call["tools"]:  # judge, summary or memory call: not part of the agent's conversation
        return [("side_calls", size) for size in sizes]
    last_assistant = max((i for i, m in enumerate(messages) if m["role"] == "assistant"), default=-1)
    tool_names = {c["id"]: c["function"]["name"] for m in messages for c in m.get("tool_calls") or []}
    parts = [("tool_schemas", call["tools_tokens"])]
    for index, (message, size) in enumerate(zip(messages, sizes)):
        kind = message.get("kind", "")
        if kind in ("memory", "summary") or tool_names.get(message.get("tool_call_id")) == "notes_read":
            component = "memory_notes"
        elif kind == "system":
            component = "system_prompt"
        elif kind == "task":
            component = "task"
        elif message["role"] == "assistant":
            component = "replayed_assistant"
        else:
            component = "new_observations" if index > last_assistant else "replayed_observations"
        parts.append((component, size))
    return parts


def split_call(call: dict, prices: dict) -> tuple[dict, dict]:
    """Tokens and cost per component. Both add up to the billed totals of the call."""
    tokens, cost = defaultdict(float), defaultdict(float)
    price, usage = prices[call["model"]], call["usage"]
    parts = prompt_parts(call)
    estimated = sum(size for _, size in parts)
    scale = (usage.get("prompt_tokens") or 0) / estimated if estimated else 0
    cached_left = usage.get("cached_prompt_tokens") or 0
    for component, size in parts:
        size *= scale
        cached = min(size, cached_left)
        cached_left -= cached
        tokens[component] += size
        cost[component] += ((size - cached) * price["input_per_1m"] + cached * price["cached_input_per_1m"]) / 1e6
    output = usage.get("completion_tokens") or 0
    tokens["output"] += output
    cost["output"] += output * price["output_per_1m"] / 1e6
    return tokens, cost


def config_name(run_dir: Path) -> str:
    """logs/<config>/<run> -> <config>. Runs directly in runs/ or logs/ are named after the run itself."""
    if run_dir.parent.name in ("runs", "logs"):
        return re.sub(r"_\d{8}_\d{6}_run\d+$", "", run_dir.name)
    return run_dir.parent.name


def read_trajectory(log_path: Path, config: str, prices: dict) -> dict:
    result_path = log_path.parent / "result.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {}
    attempt, calls, waited = 1, [], 0
    for entry in read_log(log_path):
        if entry["type"] == "attempt_start":
            attempt = entry["attempt"]
        elif entry["type"] == "retry" and entry["error"] == "RateLimitError":
            waited += RATE_LIMIT_WAIT_S
        elif entry["type"] == "call":
            calls.append({**entry, "attempt": attempt})
    costs = [call_cost(c, prices) for c in calls]
    retried = sum(cost for c, cost in zip(calls, costs) if c["attempt"] < attempt and c["tools"])
    row = {
        "config": config, "run": log_path.parent.parent.name, "task": log_path.parent.name,
        "success": bool(result.get("success")), "stop_reason": result.get("stop_reason", "error"),
        "attempts": attempt, "steps": result.get("steps", 0), "calls": len(calls),
        "wall_clock_s": result.get("wall_clock_s", sum(c["duration_s"] for c in calls)) - waited,
        "rate_limit_wait_s": waited,
        "prompt_tokens": sum(c["usage"].get("prompt_tokens") or 0 for c in calls),
        "cached_prompt_tokens": sum(c["usage"].get("cached_prompt_tokens") or 0 for c in calls),
        "completion_tokens": sum(c["usage"].get("completion_tokens") or 0 for c in calls),
        "cost_usd": sum(costs), "retry_cost_usd": retried,
        "gateway_cost_usd": sum(c["usage"].get("cost_usd") or 0 for c in calls),
        "calls_with_prefix_hit": sum(1 for c in calls if c["usage"].get("cached_prompt_tokens")),
        "replayed_calls": sum(1 for c in calls if c["from_cache"] or c["usage"].get("gateway_cache_hit")),
        "loop": (result.get("policy_stats") or {}).get("loop", {}),
        "_calls": calls,
    }
    for component in COMPONENTS:
        row[f"tokens_{component}"] = row[f"cost_{component}"] = 0.0
    for call in calls:
        tokens, cost = split_call(call, prices)
        for component in tokens:
            row[f"tokens_{component}"] += tokens[component]
            row[f"cost_{component}"] += cost[component]
    return row


def summarise(config: str, rows: list[dict], memory_calls: list[dict], pricing: dict) -> dict:
    prices, infra = pricing["models"], pricing["infrastructure"]

    def total(key: str) -> float:
        return sum(row[key] for row in rows)

    n, successes = len(rows), sum(row["success"] for row in rows)
    completed = sum(row["stop_reason"] == "submitted" for row in rows)
    memory_cost = sum(call_cost(c, prices) for c in memory_calls)
    model_cost = total("cost_usd") + memory_cost
    infrastructure = total("wall_clock_s") / 3600 * infra["compute_per_hour"]
    minutes = n * infra["review_minutes_per_attempt"] + (n - successes) * infra["rework_minutes_per_failed_task"]
    human = minutes / 60 * infra["engineer_per_hour"]
    full_cost = model_cost + infrastructure + human
    prompt = total("prompt_tokens")
    summary = {
        "config": config, "runs": len({row["run"] for row in rows}), "trajectories": n, "completed": completed,
        "successes": successes, "success_rate": successes / n,
        "model_cost_usd": model_cost,
        "model_cost_per_completed": model_cost / completed if completed else None,
        "model_cost_per_success": model_cost / successes if successes else None,
        "full_cost_per_success": full_cost / successes if successes else None,
        "mean_latency_s": total("wall_clock_s") / n, "rate_limit_wait_s": total("rate_limit_wait_s"), "mean_steps": total("steps") / n,
        "term1_calls": model_cost - total("retry_cost_usd"), "term2_infrastructure": infrastructure,
        "term3_retries": total("retry_cost_usd"), "term4_human": human,
        "prompt_tokens": prompt, "cached_prompt_tokens": total("cached_prompt_tokens"),
        "completion_tokens": total("completion_tokens"),
        "cached_share": total("cached_prompt_tokens") / prompt if prompt else 0,
        "calls": total("calls"), "calls_with_prefix_hit": total("calls_with_prefix_hit"),
        "calls_without_prefix_hit": total("calls") - total("calls_with_prefix_hit"),
        "memory_calls": len(memory_calls), "memory_cost_usd": memory_cost,
        "gateway_cost_usd": total("gateway_cost_usd") + sum(c["usage"].get("cost_usd") or 0 for c in memory_calls),
        "replayed_calls": total("replayed_calls"),
    }
    for component in COMPONENTS:
        summary[f"tokens_{component}"] = total(f"tokens_{component}")
        summary[f"cost_{component}"] = total(f"cost_{component}")
    for number in range(1, max(row["attempts"] for row in rows) + 1):
        summary[f"solved_at_attempt_{number}"] = sum(r["success"] and r["attempts"] == number for r in rows)
    judged = [row["loop"] for row in rows if "weak_solved" in row["loop"]]
    if judged:  # cascade: how good was the escalation signal, compared with the hidden check?
        summary["right_accept"] = sum(not j["escalated"] and j["weak_solved"] for j in judged)
        summary["wrong_accept"] = sum(not j["escalated"] and not j["weak_solved"] for j in judged)
        summary["right_escalation"] = sum(j["escalated"] and not j["weak_solved"] for j in judged)
        summary["needless_escalation"] = sum(j["escalated"] and j["weak_solved"] for j in judged)
    return summary


def write_csv(path: Path, rows: list[dict]) -> None:
    fields = list(dict.fromkeys(key for row in rows for key in row if not key.startswith("_")))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 8) if isinstance(v, float) else v for k, v in row.items()})


def call_table(row: dict, prices: dict) -> list[dict]:
    """One line per call: which component grew, and when."""
    table = []
    for number, call in enumerate(row["_calls"], start=1):
        tokens, cost = split_call(call, prices)
        table.append({"task": row["task"], "run": row["run"], "call": number, "attempt": call["attempt"],
                      "tag": call["tag"], "model": call["model"],
                      "prompt_tokens": call["usage"].get("prompt_tokens") or 0,
                      "cached_prompt_tokens": call["usage"].get("cached_prompt_tokens") or 0,
                      "cost_usd": sum(cost.values()),
                      **{f"tokens_{c}": tokens.get(c, 0.0) for c in COMPONENTS},
                      **{f"cost_{c}": cost.get(c, 0.0) for c in COMPONENTS}})
    return table


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", type=Path, nargs="+", help="folders that contain run directories")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "results")
    parser.add_argument("--pricing", type=Path, default=LAB / "pricing.json")
    args = parser.parse_args()
    pricing = json.loads(args.pricing.read_text(encoding="utf-8"))

    log_paths = sorted({path.resolve() for folder in args.logs for path in folder.rglob("llm.jsonl")})
    if not log_paths:
        raise SystemExit("no llm.jsonl found")
    by_config: dict[str, list[dict]] = defaultdict(list)
    run_dirs: dict[str, set[Path]] = defaultdict(set)
    for path in log_paths:
        run_dir = path.parent.parent
        config = config_name(run_dir)
        by_config[config].append(read_trajectory(path, config, pricing["models"]))
        run_dirs[config].add(run_dir)

    args.out.mkdir(parents=True, exist_ok=True)
    summaries = []
    for config, rows in by_config.items():
        memory_calls = [c for run_dir in run_dirs[config] for c in read_log(run_dir / "memory_llm.jsonl")
                        if c["type"] == "call"]
        summaries.append(summarise(config, rows, memory_calls, pricing))
        longest = max(rows, key=lambda row: row["calls"])
        if longest["_calls"]:
            write_csv(args.out / f"longest_{config}.csv", call_table(longest, pricing["models"]))
    write_csv(args.out / "summary.csv", summaries)
    write_csv(args.out / "trajectories.csv", [row for rows in by_config.values() for row in rows])
    (args.out / "summary.json").write_text(json.dumps(summaries, indent=2), encoding="utf-8")

    print(f"{'config':<30}{'success':>10}{'model $/success':>17}{'full $/success':>16}{'latency s':>11}{'cached':>8}")
    for s in summaries:
        model, full = ("-" if s[k] is None else f"{s[k]:.{d}f}"
                       for k, d in (("model_cost_per_success", 5), ("full_cost_per_success", 2)))
        solved = f"{s['successes']}/{s['trajectories']}"
        print(f"{s['config']:<30}{solved:>10}{model:>17}{full:>16}{s['mean_latency_s']:>11.1f}{s['cached_share']:>8.0%}")
    for s in summaries:
        if s["replayed_calls"]:
            print(f"WARNING {s['config']}: {s['replayed_calls']} calls may be cached answers, not new measurements "
                  "(from_cache or gateway_cache_hit in the log)")
        if s["gateway_cost_usd"] and abs(s["gateway_cost_usd"] - s["model_cost_usd"]) > 0.02 * s["model_cost_usd"]:
            print(f"WARNING {s['config']}: the gateway reports ${s['gateway_cost_usd']:.5f}, "
                  f"we compute ${s['model_cost_usd']:.5f}")
    print(f"written to {args.out}")


if __name__ == "__main__":
    main()
